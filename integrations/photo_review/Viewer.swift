import SwiftUI
import Photos
import PhotosUI
import AVKit

// Command Line Tools may ship the State wrapper without the SwiftUI macro plugin.
typealias ViewState<T> = SwiftUI.State<T>

@MainActor
final class MediaLoader: ObservableObject {
    @Published var image: NSImage?
    @Published var player: AVPlayer?
    @Published var motion: PHLivePhoto?
    @Published var status = ""
    @Published var loading = false
    @Published var original = false
    private var request = PHInvalidImageRequestID
    private var token = UUID()

    func stop() {
        token = UUID()
        if request != PHInvalidImageRequestID { PHImageManager.default().cancelImageRequest(request) }
        request = PHInvalidImageRequestID
        player?.pause()
        player = nil
        motion = nil
        loading = false
        status = ""
    }

    func picture(_ asset: PHAsset, size: CGFloat, full: Bool = false, network: Bool = false) {
        stop()
        if !network {
            image = nil
            original = false
        }
        let preview = min(size, 480)
        // An optimized library may have a medium preview but no full-size
        // cache. Never replace a successful local response with a nil result.
        let steps: [CGFloat] = network ? [size] : (size > preview ? [preview, size] : [preview])
        requestPicture(asset, sizes: steps, full: full, network: network, fast: false)
    }

    private func requestPicture(_ asset: PHAsset, sizes: [CGFloat], full: Bool, network: Bool, fast: Bool) {
        guard let size = sizes.first else { return }
        let key = token
        loading = network
        status = network ? "正在载入…" : ""
        let options = PHImageRequestOptions()
        options.deliveryMode = fast ? .fastFormat : .highQualityFormat
        options.resizeMode = full ? .none : .fast
        options.version = full ? .original : .current
        options.isNetworkAccessAllowed = network
        let target = full ? PHImageManagerMaximumSize : CGSize(width: size, height: size)
        request = PHImageManager.default().requestImage(for: asset, targetSize: target,
            contentMode: .aspectFit, options: options) { [weak self] image, info in
            let degraded = info?[PHImageResultIsDegradedKey] as? Bool == true
            DispatchQueue.main.async {
                guard let self, self.token == key else { return }
                self.loading = false
                if let image {
                    self.image = image
                    self.original = full && !degraded
                    self.status = fast ? "仅有小缩略图" : ""
                } else if network {
                    self.status = "未能载入，请检查 iCloud 连接后重试"
                }
                if sizes.count > 1 {
                    self.requestPicture(asset, sizes: Array(sizes.dropFirst()), full: false, network: false, fast: false)
                } else if self.image == nil && !network {
                    if fast {
                        self.status = "本机无预览，请播放视频或载入原图"
                    } else {
                        self.requestPicture(asset, sizes: [320], full: false, network: false, fast: true)
                    }
                }
            }
        }
    }

    func play(_ asset: PHAsset) {
        stop()
        let key = token
        loading = true
        status = "正在准备播放…"
        let options = PHVideoRequestOptions()
        options.isNetworkAccessAllowed = true
        options.version = .current
        request = PHImageManager.default().requestPlayerItem(forVideo: asset, options: options) {
            [weak self] item, _ in
            DispatchQueue.main.async {
                guard let self, self.token == key else { return }
                self.loading = false
                guard let item else { self.status = "无法播放，请检查 iCloud 连接后重试"; return }
                let video = AVPlayer(playerItem: item)
                self.status = ""
                self.player = video
                video.play()
            }
        }
    }

    func live(_ asset: PHAsset) {
        stop()
        let key = token
        loading = true
        status = "正在载入实况…"
        let options = PHLivePhotoRequestOptions()
        options.isNetworkAccessAllowed = true
        options.deliveryMode = .highQualityFormat
        request = PHImageManager.default().requestLivePhoto(for: asset,
            targetSize: CGSize(width: 1600, height: 1600), contentMode: .aspectFit, options: options) {
            [weak self] photo, _ in
            DispatchQueue.main.async {
                guard let self, self.token == key else { return }
                self.loading = false
                self.status = photo == nil ? "无法载入实况，请重试" : ""
                self.motion = photo
            }
        }
    }
}

private struct Movie: NSViewRepresentable {
    let player: AVPlayer
    func makeNSView(context: Context) -> AVPlayerView {
        let view = AVPlayerView()
        view.controlsStyle = .inline
        view.showsFullScreenToggleButton = true
        view.showsFrameSteppingButtons = true
        view.showsTimecodes = true
        return view
    }
    func updateNSView(_ view: AVPlayerView, context: Context) { view.player = player }
    static func dismantleNSView(_ view: AVPlayerView, coordinator: ()) {
        view.player?.pause()
        view.player = nil
    }
}

private struct Motion: NSViewRepresentable {
    let live: PHLivePhoto
    func makeNSView(context: Context) -> PHLivePhotoView { PHLivePhotoView() }
    func updateNSView(_ view: PHLivePhotoView, context: Context) {
        guard view.livePhoto !== live else { return }
        view.livePhoto = live
        view.startPlayback(with: .full)
    }
}

struct Thumbnail: View {
    let asset: PHAsset
    @StateObject private var media = MediaLoader()
    var body: some View {
        ZStack {
            Color.black.opacity(0.88)
            if let picture = media.image {
                Image(nsImage: picture).resizable().scaledToFit()
            } else {
                Image(systemName: "icloud").foregroundStyle(.white.opacity(0.8))
            }
            if asset.mediaType == .video {
                Image(systemName: "play.circle.fill").font(.title2)
                    .foregroundStyle(.white).shadow(radius: 3)
            }
        }
        .clipShape(RoundedRectangle(cornerRadius: 7))
        .onAppear { media.picture(asset, size: 320) }
        .onDisappear { media.stop() }
    }
}

private struct ZoomImage: View {
    let image: NSImage
    @Binding var zoom: CGFloat
    @ViewState private var origin = CGSize.zero
    @GestureState private var drag = CGSize.zero
    @GestureState private var pinch: CGFloat = 1

    private func clamped(_ point: CGSize, _ size: CGSize, _ scale: CGFloat) -> CGSize {
        let x = max(0, (scale - 1) * size.width / 2)
        let y = max(0, (scale - 1) * size.height / 2)
        return CGSize(width: min(x, max(-x, point.width)), height: min(y, max(-y, point.height)))
    }

    var body: some View {
        GeometryReader { geometry in
            let scale = min(12, max(1, zoom * pinch))
            let size = geometry.size
            let point = CGSize(width: origin.width + drag.width, height: origin.height + drag.height)
            Image(nsImage: image).resizable().scaledToFit()
                .accessibilityLabel("已载入画面")
                .frame(width: size.width, height: size.height)
                .scaleEffect(scale)
                .offset(clamped(point, size, scale))
                .frame(width: size.width, height: size.height)
                .contentShape(Rectangle()).clipped()
                .gesture(DragGesture().updating($drag) { value, delta, _ in
                    delta = value.translation
                }.onEnded { value in
                    origin = clamped(CGSize(width: origin.width + value.translation.width,
                                            height: origin.height + value.translation.height), size, zoom)
                })
                .simultaneousGesture(MagnificationGesture().updating($pinch) { value, scale, _ in
                    scale = value
                }.onEnded { zoom = max(1, min(12, zoom * $0)) })
                .onTapGesture(count: 2) { zoom = zoom == 1 ? 3 : 1 }
                .onChange(of: zoom) { _, z in origin = clamped(origin, size, z) }
        }
    }
}

struct Viewer: View {
    let info: AssetInfo
    @StateObject private var media = MediaLoader()
    @ViewState private var zoom: CGFloat = 1
    @EnvironmentObject var desk: Desk

    var body: some View {
        VStack(spacing: 7) {
            ZStack {
                Color(white: 0.075)
                if let player = media.player {
                    Movie(player: player)
                } else if let live = media.motion {
                    Motion(live: live)
                } else if let image = media.image {
                    ZoomImage(image: image, zoom: $zoom)
                }
                if info.video && media.player == nil && !media.loading {
                    Button { media.play(info.asset) } label: {
                        Image(systemName: "play.circle.fill").font(.system(size: 48))
                            .foregroundStyle(.white).shadow(radius: 6)
                    }.buttonStyle(.plain).help("播放这段视频，必要时从 iCloud 载入")
                }
                if media.loading { ProgressView().controlSize(.large) }
                if !media.status.isEmpty {
                    VStack {
                        Spacer()
                        Text(media.status).foregroundStyle(.white)
                            .padding(6).background(.black.opacity(0.65), in: Capsule())
                            .padding(.bottom, 12)
                    }
                }
            }.clipShape(RoundedRectangle(cornerRadius: 10))
            HStack(spacing: 9) {
                if info.video {
                    if media.player == nil {
                        Button("播放视频", systemImage: "play.fill") { media.play(info.asset) }
                            .disabled(media.loading)
                    } else {
                        Button("返回封面") { media.stop() }
                    }
                    Spacer()
                    Text(info.duration).monospacedDigit()
                } else if media.motion != nil {
                    Button("返回照片") { media.stop() }
                    Spacer()
                } else {
                    Button(media.original ? "返回当前版本" : "载入原图") {
                        let full = !media.original
                        media.picture(info.asset, size: 2400, full: full, network: true)
                    }.disabled(media.loading)
                    if info.revision.live {
                        Button("实况") { media.live(info.asset) }.disabled(media.loading)
                    }
                    if media.original { Text("原图").foregroundStyle(.secondary) }
                    Spacer(minLength: 1)
                    Image(systemName: "minus.magnifyingglass")
                    Slider(value: $zoom, in: 1...12).frame(minWidth: 52, maxWidth: 140)
                    Button(String(format: "%.1f×", zoom)) { zoom = 1 }
                        .monospacedDigit().help("适应窗口")
                }
            }.controlSize(.small).frame(height: 24)
        }
        .onAppear { media.picture(info.asset, size: 2400) }
        .onDisappear { media.stop() }
        .onChange(of: desk.reviewing) { _, showing in if showing { media.player?.pause() } }
    }
}
