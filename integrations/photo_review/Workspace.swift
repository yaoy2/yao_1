import AppKit
import SwiftUI

extension Section {
    var symbol: String {
        switch self {
        case .video: "film.stack"
        case .exact: "checkmark.rectangle.on.rectangle"
        case .possible: "square.on.square.dashed"
        case .similar: "photo.on.rectangle.angled"
        case .picks: "sparkles"
        case .movies: "film"
        case .shots: "rectangle.dashed"
        case .photos: "photo.stack"
        case .keep: "bookmark"
        case .pending: "trash"
        }
    }
}

private struct Rail: View {
    @EnvironmentObject var desk: Desk
    private func menu(_ label: String, _ sections: [Section]) -> some View {
        VStack(alignment: .leading, spacing: 3) {
            Text(label).font(.caption.weight(.medium)).foregroundStyle(.secondary)
                .padding(.horizontal, 10).padding(.bottom, 3)
            ForEach(sections) { section in
                let selected = desk.scope == section
                Button { desk.navigate(section) } label: {
                    HStack(spacing: 8) {
                        Image(systemName: section.symbol).frame(width: 18)
                        Text(section.title).fontWeight(selected ? .semibold : .regular)
                        Spacer()
                        Text("\(desk.count(section))").font(.caption).monospacedDigit()
                            .foregroundStyle(selected ? Color.white : .secondary)
                    }
                    .padding(.horizontal, 9).frame(height: 32)
                    .foregroundStyle(selected ? Color.white : .primary)
                    .background(selected ? Color.accentColor : .clear, in: RoundedRectangle(cornerRadius: 8))
                    .contentShape(Rectangle())
                }.buttonStyle(.plain)
            }
        }
    }

    var body: some View {
        VStack(alignment: .leading, spacing: 17) {
            menu("比对组", [.video, .exact, .possible, .similar])
            menu("浏览", [.picks, .movies, .shots, .photos])
            menu("我的选择", [.keep, .pending])
            Spacer(minLength: 4)
            Button { Task { await desk.refresh() } } label: {
                Label("刷新图库", systemImage: "arrow.clockwise")
            }.buttonStyle(.borderless)
            Text("比对组来自盘点报告。\n刷新会同步当前可见项目。")
                .font(.caption).foregroundStyle(.secondary).fixedSize(horizontal: false, vertical: true)
        }
        .padding(.horizontal, 12).padding(.vertical, 16)
        .frame(width: 194).background(.bar)
    }
}

private struct Controls: View {
    let info: AssetInfo
    @EnvironmentObject var desk: Desk

    var body: some View {
        let id = info.id
        let kept = desk.choices.kept.contains(id)
        let marked = desk.choices.pending[id] != nil
        HStack(spacing: 8) {
            Button(kept ? "取消保留" : "保留", systemImage: kept ? "bookmark.fill" : "bookmark") {
                desk.keep(id)
            }.tint(.teal).help("保留会撤销待删除标记")
            if marked {
                Button("撤销待删", systemImage: "arrow.uturn.backward") { desk.toggleDelete(id) }
                    .buttonStyle(.borderedProminent).tint(.red)
            } else {
                Button("选入待删", systemImage: "trash") { desk.toggleDelete(id) }
                    .foregroundStyle(kept || info.blocked != nil ? Color.secondary : .red)
                    .disabled(kept || info.blocked != nil)
                    .help(info.blocked ?? (kept ? "请先取消保留" : "只添加到待删除清单"))
            }
        }
    }
}

private struct Pane: View {
    let info: AssetInfo
    let pinned: Bool
    @EnvironmentObject var desk: Desk

    var body: some View {
        let marked = desk.choices.pending[info.id] != nil
        VStack(alignment: .leading, spacing: 6) {
            HStack(spacing: 7) {
                if pinned { Image(systemName: "pin.fill").foregroundStyle(Color.accentColor) }
                Text(info.serial).font(.system(.body, design: .monospaced).weight(.medium))
                    .foregroundStyle(.secondary)
                Text(info.name).fontWeight(.medium).lineLimit(1).truncationMode(.middle)
                    .help(info.name)
                Spacer(minLength: 2)
                if marked { Text("待删除").bold().foregroundStyle(.red) }
                if desk.choices.kept.contains(info.id) { Text("已保留").bold().foregroundStyle(.teal) }
            }
            Viewer(info: info)
            HStack {
                VStack(alignment: .leading, spacing: 2) {
                    Text(info.time).monospacedDigit().lineLimit(1).minimumScaleFactor(0.8)
                    Text("\(info.asset.pixelWidth) × \(info.asset.pixelHeight)  ·  \(fileSize(info.bytes))")
                        .font(.caption).foregroundStyle(.secondary)
                }
                Spacer(minLength: 4)
                Controls(info: info)
            }
            Text(info.blocked ?? (info.warning.isEmpty ? "未收藏 · 无普通相簿记录" : info.warning))
                .font(.callout).lineLimit(1).help(info.blocked ?? info.warning)
                .foregroundStyle(info.warning.isEmpty && info.blocked == nil ? Color.secondary : .orange)
        }
        .padding(10)
        .background(Color(nsColor: .controlBackgroundColor), in: RoundedRectangle(cornerRadius: 14))
        .overlay(RoundedRectangle(cornerRadius: 14).stroke(
            marked ? .red : (pinned ? Color.accentColor : Color.secondary.opacity(0.16)), lineWidth: marked ? 2 : 1))
        .frame(minWidth: 350, maxWidth: .infinity, maxHeight: .infinity)
    }
}

private struct SelectionBar: View {
    @EnvironmentObject var desk: Desk

    var body: some View {
        HStack(spacing: 10) {
            Toggle(isOn: $desk.multiSelect) {
                Label(desk.multiSelect ? "结束多选" : "多选", systemImage: "checkmark.circle")
            }
            .toggleStyle(.button)
            .help("多选时，点缩略图切换待删标记。退出多选会保留标记。")
            if let group = desk.currentGroup {
                let pending = group.members.filter { desk.choices.pending[$0] != nil }.count
                let kept = group.members.filter { desk.choices.kept.contains($0) }.count
                Button("整组待删", systemImage: "checkmark.circle.fill") { desk.selectGroup() }
                    .disabled(pending + kept == group.members.count)
                    .help("将当前比对组加入待删，跳过已保留、系统连拍和不可删除的项目")
                Button("撤选本组") { desk.deselectGroup() }
                    .disabled(pending == 0)
                    .help("仅撤销本组的待删标记")
                Text("本组待删 \(pending)/\(group.members.count)")
                    .monospacedDigit()
                    .foregroundStyle(pending == group.members.count ? Color.red : .secondary)
                if kept > 0 { Text("保留 \(kept)").foregroundStyle(.teal) }
            }
            Spacer(minLength: 0)
            Text(desk.multiSelect ? "点缩略图选入待删，再点撤选" : "点图查看，点右上角圆圈选入待删")
                .font(.caption).foregroundStyle(.secondary).lineLimit(1)
        }
        .controlSize(.small)
    }
}

private struct Filmstrip: View {
    @EnvironmentObject var desk: Desk
    var body: some View {
        ScrollViewReader { proxy in
            ScrollView(.horizontal) {
                LazyHStack(spacing: 9) {
                    ForEach(desk.visible, id: \.self) { id in
                        let selected = desk.current == id || desk.pinned == id
                        let pending = desk.choices.pending[id] != nil
                        let kept = desk.choices.kept.contains(id)
                        Button {
                            if desk.multiSelect && !kept { desk.toggleDelete(id) }
                            else { desk.focus(id) }
                        } label: {
                            VStack(spacing: 4) {
                                if let asset = desk.library.assets[id] {
                                    Thumbnail(asset: asset).frame(width: 112, height: 68)
                                } else {
                                    Text("已不可见").frame(width: 112, height: 68)
                                }
                                HStack(spacing: 4) {
                                    if id == desk.pinned { Image(systemName: "pin.fill") }
                                    Text(desk.code(id)).monospacedDigit()
                                    Spacer()
                                    if pending { Image(systemName: "trash.fill").foregroundStyle(.red) }
                                    if kept {
                                        Image(systemName: "bookmark.fill").foregroundStyle(.teal)
                                    }
                                }.font(.caption).frame(width: 108)
                            }
                            .padding(4)
                            .background(selected ? Color.accentColor.opacity(0.12) : .clear,
                                        in: RoundedRectangle(cornerRadius: 10))
                            .overlay(RoundedRectangle(cornerRadius: 10)
                                .stroke(pending ? Color.red : (selected ? Color.accentColor : Color.clear),
                                        lineWidth: selected ? 2 : 1))
                            .contentShape(Rectangle())
                        }
                        .buttonStyle(.plain)
                        .overlay(alignment: .topTrailing) {
                            if !kept {
                                Button { desk.toggleDelete(id) } label: {
                                    Image(systemName: pending ? "checkmark.circle.fill" : "circle")
                                        .font(.system(size: 20, weight: .semibold))
                                        .foregroundStyle(.white)
                                        .background(pending ? Color.red : .black.opacity(0.5), in: Circle())
                                        .frame(width: 30, height: 30)
                                        .contentShape(Rectangle())
                                }
                                .buttonStyle(.plain)
                                .accessibilityLabel("\(pending ? "撤销待删" : "选入待删") \(desk.code(id))")
                                .help(pending ? "撤销待删" : "选入待删")
                                .padding(3)
                            }
                        }
                        .id(id)
                    }
                }.padding(2)
            }.frame(height: 111)
                .onChange(of: desk.current, initial: true) { _, id in
                    if let id { proxy.scrollTo(id, anchor: .center) }
                }
        }
    }
}

private struct GroupBar: View {
    @EnvironmentObject var desk: Desk
    var body: some View {
        let section = desk.scope
        let count = desk.count(section)
        HStack(spacing: 10) {
            VStack(alignment: .leading, spacing: 3) {
                Text(section.title).font(.title2.bold())
                Text(section.note).font(.callout).foregroundStyle(.secondary).lineLimit(2)
            }
            Spacer()
            if section.grouped && count > 0 {
                Button { desk.navigate(section, group: desk.group - 1) } label: {
                    Image(systemName: "chevron.left")
                }.disabled(desk.group == 0).help("上一组")
                let numbers = desk.library.groupNumbers[section] ?? []
                Picker("组别", selection: Binding(get: { desk.group },
                    set: { desk.navigate(section, group: $0) })) {
                    ForEach(numbers.indices, id: \.self) { i in
                        Text("第 \(numbers[i]) 组").tag(i)
                    }
                }.frame(width: 113).labelsHidden()
                Button { desk.navigate(section, group: desk.group + 1) } label: {
                    Image(systemName: "chevron.right")
                }.disabled(desk.group + 1 >= count).help("下一组")
            } else if !section.grouped {
                TextField("编号、日期、分类或文件名", text: $desk.search)
                    .textFieldStyle(.roundedBorder).frame(width: 215)
                    .onChange(of: desk.search) { _, _ in desk.rebuild() }
            }
        }
    }
}

struct Workspace: View {
    @EnvironmentObject var desk: Desk

    private var topBar: some View {
        HStack(spacing: 8) {
            let position = desk.visible.firstIndex(of: desk.current ?? "").map { $0 + 1 } ?? 0
            Button { desk.move(-1) } label: { Image(systemName: "arrow.left") }
                .disabled(position <= 1).help("上一项")
            Text("\(position) / \(desk.visible.count)").monospacedDigit()
            Button { desk.move(1) } label: { Image(systemName: "arrow.right") }
                .disabled(position >= desk.visible.count).help("下一项")
            Button(desk.pinned == nil ? "并排对比" : "结束对比", systemImage: "rectangle.split.2x1") {
                desk.pin()
            }.disabled(desk.visible.count < 2)
            if desk.scope.grouped && desk.visible.count > 1 {
                CheckOriginals(ids: desk.visible)
                    .id(desk.visible)
            }
            Spacer()
            if !desk.notice.isEmpty {
                Text(desk.notice).foregroundStyle(.secondary).font(.caption).lineLimit(2)
            }
            Button("核对待删（\(desk.choices.pending.count)）", systemImage: "checklist") {
                desk.reviewing = true
            }.buttonStyle(.borderedProminent).disabled(desk.choices.pending.isEmpty)
        }
    }

    @ViewBuilder
    private func pane(_ id: String, pinned: Bool) -> some View {
        if let info = desk.info(id) {
            Pane(info: info, pinned: pinned).id(id)
        } else {
            VStack(spacing: 12) {
                Text("\(desk.code(id))  在当前图库中不可见")
                if desk.choices.pending[id] != nil {
                    Button("撤销待删") { desk.toggleDelete(id) }
                } else if desk.choices.kept.contains(id) {
                    Button("取消保留") { desk.keep(id) }
                }
            }.frame(maxWidth: .infinity, maxHeight: .infinity)
        }
    }

    var body: some View {
        HStack(spacing: 0) {
            Rail()
            Divider()
            VStack(spacing: 10) {
                GroupBar()
                topBar
                if let selected = desk.current {
                    HStack(spacing: 12) {
                        if let id = desk.pinned { pane(id, pinned: true) }
                        pane(selected, pinned: false)
                    }
                    if desk.scope != .keep { SelectionBar() }
                    Filmstrip()
                    Text("双击放大，拖动查看细节。播放、载入原图或校验时可能从 iCloud 下载。标记自动保存在本机。")
                        .font(.caption).foregroundStyle(.secondary)
                } else {
                    ContentUnavailableView("当前没有项目", systemImage: "photo.on.rectangle",
                        description: Text(desk.search.isEmpty ? "换一个分类，或刷新图库。" : "试试其他日期、文件名或编号。"))
                }
            }
            .padding(.horizontal, 16).padding(.vertical, 12)
            .frame(maxWidth: .infinity, maxHeight: .infinity).id(desk.generation)
        }
    }
}
