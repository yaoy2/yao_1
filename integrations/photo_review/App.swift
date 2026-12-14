import AppKit
import SwiftUI
import Darwin

private struct DeleteReview: View {
    @EnvironmentObject var desk: Desk
    @ViewState private var clear = false

    private var confirm: Binding<Bool> {
        Binding(get: { desk.approved != nil }, set: { if !$0 { desk.approved = nil } })
    }

    private func item(_ id: String) -> some View {
        HStack(spacing: 12) {
            if let info = desk.info(id) {
                Thumbnail(asset: info.asset).id(id).frame(width: 108, height: 72)
                VStack(alignment: .leading, spacing: 3) {
                    Text("\(info.serial)   \(info.name)").bold().lineLimit(1).truncationMode(.middle)
                    Text(info.metadata).font(.callout).foregroundStyle(.secondary)
                    if !info.warning.isEmpty { Text(info.warning).foregroundStyle(.orange) }
                    if info.revision != desk.choices.pending[id] {
                        Text("原件或相簿已改变，请撤选后重新查看。").foregroundStyle(.red)
                    }
                }
            } else { Text("\(desk.code(id)) 已不可见，请撤选。").foregroundStyle(.red) }
            Spacer()
            Button("撤选") { desk.toggleDelete(id) }
        }.padding(.vertical, 5)
    }

    var body: some View {
        let count = desk.choices.pending.count
        let affected = desk.wholeGroups
        let decision = desk.approved
        VStack(alignment: .leading, spacing: 12) {
            Text("核对待删除的 \(count) 项").font(.title2.bold())
            Text("开启 iCloud 照片时，删除会同步到其他设备。共享图库中的其他成员也会受到影响。删除的项目通常可在「最近删除」中恢复 30 天。")
                .fixedSize(horizontal: false, vertical: true)
            if affected > 0 {
                Label("有 \(affected) 个比对组的可见项目全部被选中。请确认是否要保留其中一份。", systemImage: "exclamationmark.triangle.fill")
                    .foregroundStyle(.orange)
            }
            List(desk.pending, id: \.self) { id in item(id) }
                .listStyle(.inset).overlay {
                    if count == 0 { Text("已全部撤选").foregroundStyle(.secondary) }
                }
            if let error = desk.error {
                Text(error).foregroundStyle(.red).textSelection(.enabled)
            }
            HStack {
                Button("返回辨认") { desk.reviewing = false }.keyboardShortcut(.cancelAction)
                Button("全部撤选") { clear = true }.disabled(count == 0)
                    .alert("撤销全部待删标记？", isPresented: $clear) {
                        Button("取消", role: .cancel) {}
                        Button("撤销标记") { desk.clearPending() }
                    } message: { Text("不会更改照片图库。") }
                Spacer()
                if desk.busy { ProgressView().controlSize(.small) }
                Button("从图库删除 \(count) 项…", role: .destructive) {
                    desk.error = nil
                    Task { await desk.prepare() }
                }
                .buttonStyle(.borderedProminent).tint(.red).disabled(count == 0)
            }
        }
        .padding(22).frame(width: 750, height: 550)
        .disabled(desk.busy).interactiveDismissDisabled(desk.busy)
        .alert("确认从照片图库删除 \(decision?.count ?? 0) 项？",
               isPresented: confirm, presenting: decision) { records in
            Button("取消", role: .cancel) {}
            Button("确认删除 \(records.count) 项", role: .destructive) {
                Task { await desk.commit(records) }
            }
        } message: { _ in
            Text((affected > 0 ? "其中 \(affected) 组将不留任何可见副本。\n" : "") +
                 "这会删除刚核对的图库项目，并同步到已开启 iCloud 照片的设备。")
        }
    }
}

private struct Root: View {
    @StateObject private var desk = Desk()
    var body: some View {
        ZStack {
            if desk.ready {
                Workspace().disabled(desk.busy)
            } else if desk.needsAccess {
                VStack(spacing: 14) {
                    Image(systemName: "photo.badge.exclamationmark").font(.largeTitle)
                    Text("需要访问「照片」图库").font(.title2.bold())
                    Text("请在系统设置 → 隐私与安全性 → 照片中允许「照片甄选」访问，然后重新读取。")
                    Button("重新读取") { Task { await desk.refresh() } }
                }
            } else if !desk.busy {
                Button("重新载入") { Task { await desk.refresh() } }
            }
            if desk.busy && !desk.reviewing {
                ProgressView("正在读取图库…").padding(20).background(.regularMaterial, in: RoundedRectangle(cornerRadius: 14))
            }
        }
        .sheet(isPresented: $desk.reviewing, onDismiss: { desk.error = nil; desk.approved = nil }) {
            DeleteReview().environmentObject(desk)
        }
        .alert("照片甄选", isPresented: Binding(
            get: { desk.error != nil && !desk.reviewing },
            set: { if !$0 { desk.error = nil } }
        )) { Button("知道了") { desk.error = nil } } message: { Text(desk.error ?? "") }
        .environmentObject(desk)
        .frame(minWidth: 1000, minHeight: 665)
        .tint(Color.accentColor)
        .task { await desk.refresh() }
    }
}

private final class Lifecycle: NSObject, NSApplicationDelegate {
    func applicationDidFinishLaunching(_ notification: Notification) {
        NSApp.setActivationPolicy(.regular)
        NSApp.activate(ignoringOtherApps: true)
    }
    func applicationShouldTerminateAfterLastWindowClosed(_ sender: NSApplication) -> Bool { true }
}

@main
struct PhotoDesk: App {
    @NSApplicationDelegateAdaptor(Lifecycle.self) private var delegate
    init() { umask(0o077) }
    var body: some Scene {
        Window("照片甄选", id: "library") { Root() }
            .defaultSize(width: 1250, height: 815)
            .windowResizability(.contentMinSize)
    }
}
