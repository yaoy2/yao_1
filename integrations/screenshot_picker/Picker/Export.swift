import Foundation

struct ExportReport: Encodable {
    var directory = ""
    var texts = 0, images = 0, unframed = 0, blank = 0, failed = 0
    var cancelled = false
    var moved = 0, retained = 0, moveFailed = 0
    var warning = ""
    var movedKeys = [String]()
}

func csvCell(_ string: String) -> String {
    let trimmed = string.trimmingCharacters(in: .whitespacesAndNewlines)
    let safe = trimmed.first.map { "=+-@".contains($0) } == true ? "'" + string : string
    return "\"" + safe.replacingOccurrences(of: "\"", with: "\"\"") + "\""
}

enum Export {
    private static func write(_ data: Data, _ name: String, in folder: URL) throws -> URL {
        let file = folder.appendingPathComponent(name)
        try data.write(to: file, options: .withoutOverwriting)
        let handle = try FileHandle(forWritingTo: file)
        try handle.synchronize()
        try handle.close()
        guard try regularData(file) == data else { throw ScreenError("文件回读不一致。") }
        return file
    }

    private static func folder() throws -> URL {
        try Paths.prepare(Paths.root)
        try Paths.prepare(Paths.results)
        let f = DateFormatter()
        f.locale = Locale(identifier: "en_US_POSIX")
        f.timeZone = TimeZone(identifier: "Asia/Shanghai")
        f.dateFormat = "yyyyMMdd_HHmmss"
        let label = f.string(from: Date()) + "_" + UUID().uuidString.prefix(6)
        let dir = Paths.results.appendingPathComponent(label, isDirectory: true)
        try Paths.fm.createDirectory(at: dir, withIntermediateDirectories: false,
                                     attributes: [.posixPermissions: 0o700])
        return dir
    }

    private static func saveProduct(_ bytes: Data, kind: Product.Kind, card: Card, mark: Mark,
                                    in dir: URL, name: String) throws -> Product {
        let folder = dir.appendingPathComponent(kind == .text ? "文案" : "图片", isDirectory: true)
        try Paths.prepare(folder)
        _ = try write(bytes, name, in: folder)
        return Product(kind: kind, batch: dir.lastPathComponent, name: name, sourceSHA: mark.sha,
                       sha: digest(bytes), date: card.date, area: kind == .text ? mark.readingArea : mark.pictureArea)
    }

    // Extraction and cleanup are separate phases. No filesystem changes to
    // the inputs until every written document and the batch index are durable.
    static func run(_ index: LibraryIndex, state: [String: Mark], keys: [String], listOnly: Bool,
                    cleanup: Choices? = nil, cancelled: () -> Bool,
                    progress: (Int, Int) -> Void) throws -> ExportReport {
        let scope = Set(keys)
        let items = index.cards.filter { scope.contains($0.key) }
        guard !items.isEmpty, items.count == keys.count else { throw ScreenError("选中的范围已变化，请重试。") }
        if !listOnly, let cleanup {
            try cleanup.checkDisk()
            guard cleanup.validated(index) == state else { throw ScreenError("标记已变化，请刷新后再提取。") }
        }
        var products = try Products.read()
        let dir = try folder()
        var report = ExportReport(directory: dir.lastPathComponent)
        var csv = "\u{feff}截图文件,图库时间（北京时间）,红心收藏,已编辑,标记,文字选框,图片选框,处理结果,文案文件,图片文件\r\n"
        var combined = ""
        var proofs = [String: VerifiedText]()
        var queue = [String]()
        for (i, item) in items.enumerated() {
            if cancelled() { report.cancelled = true; break }
            autoreleasepool {
                let key = item.key
                let m = state[key]
                let base = (item.file as NSString).deletingPathExtension
                var statuses = [String]()
                var txt = "", img = ""
                if m?.action == .trash { statuses.append("待删除，未执行") }
                else if listOnly { statuses.append("仅导出清单") }
                else if let m, m.action.wantsText || m.action.wantsImage {
                    do {
                        guard try index.record(key).sha == m.sha else { throw ScreenError("内容已变化。") }
                        let data = try index.data(key)
                        if m.action.wantsText {
                            do {
                                let text = try OCR.text(data, cut: m.readingArea, cleanUI: item.douyin && m.readingArea == nil)
                                    .trimmingCharacters(in: .whitespacesAndNewlines)
                                if !text.unicodeScalars.contains(where: CharacterSet.alphanumerics.contains) {
                                    statuses.append("未识别到正文，保留截图")
                                    report.blank += 1
                                } else {
                                    let product = try saveProduct(Data((text+"\n").utf8), kind: .text, card: item,
                                                                  mark: m, in: dir, name: base + ".txt")
                                    products.texts[key] = product
                                    combined += "【\(item.date)】 \(item.file)\n\(text)\n\n"
                                    txt = "文案/" + product.name
                                    report.texts += 1
                                    if cleanup != nil && m.action == .text && !item.favorite {
                                        let verified = VerifiedText(mark: m, file: try product.url(), sha: product.sha)
                                        try verified.check()
                                        proofs[key] = verified
                                        statuses.append("文案已回读，清理情况见清理记录")
                                    } else {
                                        statuses.append(item.favorite ? "已识字，红心保护" : "已识字，保留截图")
                                    }
                                }
                            } catch {
                                statuses.append("文案处理失败，保留截图")
                                report.failed += 1
                            }
                        }
                        if m.action.wantsImage {
                            do {
                                let content: (Data, Product.Kind)?
                                if let cut = m.pictureArea {
                                    content = (try Imaging.cutPNG(data, cut: cut), .crop)
                                } else if let ready = products.valid(key, index: index, image: true), ready.area == nil {
                                    content = (try ready.verified(), ready.kind)
                                } else { content = nil }
                                if let (bytes, kind) = content {
                                    let saved = try saveProduct(bytes, kind: kind, card: item, mark: m,
                                                                in: dir, name: base + "_主体.png")
                                    // Preserve an earlier reviewed repair when exporting a manual variant.
                                    if products.images[key]?.area != nil || products.images[key] == nil {
                                        products.images[key] = saved
                                    }
                                    img = "图片/" + saved.name
                                    report.images += 1
                                    statuses.append(kind == .repair ? "已复用修复成品" : "原像素裁剪")
                                } else {
                                    queue.append(item.file)
                                    report.unframed += 1
                                    statuses.append("已列入待修复，原截图保留")
                                }
                            } catch {
                                statuses.append("图片处理失败，原截图保留")
                                report.failed += 1
                            }
                        }
                    } catch {
                        statuses.append("副本校验失败，保留截图")
                        report.failed += 1
                    }
                } else { statuses.append("未处理") }
                let row = [item.file, item.date, item.favorite ? "是" : "否", item.edited ? "是" : "否",
                           m?.action.title ?? "未选择", m?.readingArea == nil ? "否" : "是",
                           m?.pictureArea == nil ? "否" : "是", statuses.joined(separator: " / "), txt, img]
                csv += row.map(csvCell).joined(separator: ",") + "\r\n"
            }
            progress(i+1, items.count)
        }
        _ = try write(Data(csv.utf8), "分拣清单.csv", in: dir)
        if !combined.isEmpty { _ = try write(Data(combined.utf8), "文案汇总.txt", in: dir) }
        if !queue.isEmpty {
            let prompt = """
            请只处理以下本机截图的图片部分。裁去页面边缘和应用界面，保留主体、构图、文字、比例和色彩。
            水印、头像、点赞、收藏、分享、播放键等覆盖画面时，仅在遮挡和必要过渡范围内进行局部 AI 修复。
            保留其余原始像素，不重画主体，不猜写看不清的文字。另存原像素对照和修复成品，不删除源截图。
            来源为「图片 / 截图整理 / 全部截图」。以下是文件名。

            """
            _ = try write(Data((prompt + queue.joined(separator: "\n") + "\n").utf8), "待修复图片.txt", in: dir)
        }
        if report.texts + report.images > 0 { try products.save() }
        if cancelled() { report.cancelled = true }
        report.retained = report.texts
        if let cleanup, !listOnly, !report.cancelled, !proofs.isEmpty {
            do {
                let plan = try RemovalPlan(ids: proofs.keys.sorted(), index: index, marks: state, texts: proofs)
                let result = try plan.move(choices: cleanup, cancelled: cancelled)
                report.moved = result.moved.count
                report.movedKeys = result.moved
                report.retained -= result.moved.count
                report.moveFailed = result.failed.count
                report.cancelled = cancelled()
            } catch {
                report.warning = "已保存文案，本批清理未执行。\(error.localizedDescription)"
                report.moveFailed = proofs.count
            }
        }
        if !proofs.isEmpty {
            let moved = Set(report.movedKeys)
            let lines = proofs.keys.sorted().compactMap { key -> String? in
                guard let item = index.records[key], let proof = proofs[key] else { return nil }
                let status = moved.contains(key) ? "已移到废纸篓" : "仍保留"
                return [item.file, proof.file.lastPathComponent, proof.sha, status].map(csvCell).joined(separator: ",")
            }
            let receipt = "\u{feff}本机截图,文字文件,文字 SHA-256,清理结果\r\n" + lines.joined(separator: "\r\n") + "\r\n"
            do { _ = try write(Data(receipt.utf8), "清理记录.csv", in: dir) }
            catch { report.warning += "清理记录写入失败，已移动 \(report.moved) 张。请勿重复执行。" }
        }
        return report
    }
}
