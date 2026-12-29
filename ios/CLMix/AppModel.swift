import Foundation
import SwiftUI
import UIKit

enum AppScreen: Equatable {
    case connect
    case auxList
    case mixer(AuxBus)
    case mixerControl
}

/// Coordinates navigation and mixer state - the Android app spreads this
/// across ConnectActivity/AuxListActivity/MixerActivity, each holding its
/// own MixerClientListener; SwiftUI's single-window model collapses that
/// into one observable source of truth driving which screen is shown.
@MainActor
final class AppModel: NSObject, ObservableObject {
    @Published var screen: AppScreen = .connect {
        didSet {
            // The only screen that locks out landscape - see AppDelegate.
            AppDelegate.lockedToPortrait = (screen == .connect)

            // However the session ended - logout, a dropped socket, a
            // rejection - a sync it was waiting on is moot.
            if screen == .connect {
                endSync()
                sosAlerts = []
            }
        }
    }
    /// The desktop is resyncing with the console - see mixerDidReceiveSync.
    /// CLMixApp puts the "Server Syncing" cover up while it is set.
    @Published var serverSyncing = false
    /// The resync is over and the screen is pulling its new info - the
    /// cover stays up, saying so, until it arrives.
    @Published var syncLoading = false
    /// What became of the last SOS, shown briefly by SosButton; nil when
    /// there is nothing to say.
    @Published var sosNotice: String?
    /// The SOS options card is up over the mixer screen - SosButton opens
    /// it, SosOptions draws it.
    @Published var sosOptionsShown = false
    /// What the SOS card offers - the server's list, see
    /// mixerDidReceiveSosOptions.
    @Published var sosOptions: [SosOption] = SosOption.builtIn
    /// Open SOS calls, oldest first, for this phone to clear - only ever
    /// filled for an account holding Mixer Control. See SosAlertCover.
    @Published var sosAlerts: [SosAlert] = []
    /// The shared chat, oldest first - see ChatView. Kept while the chat
    /// is closed so it opens with what was said meanwhile.
    @Published var chatMessages: [ChatMessage] = []
    /// The logged-in account's profile for the menu header and
    /// ProfileView; nil against a desktop too old to have profiles.
    @Published var profile: AccountProfile?
    /// Chat senders' pictures by username; a username mapped to nil
    /// has none. See ChatView.
    @Published var chatPictures: [String: Data?] = [:]
    /// Senders already asked about, so each is fetched once.
    private var picturesRequested: Set<String> = []
    /// ProfileView's answer to its next edit.
    var pendingProfileCompletion: ((Bool, String?) -> Void)?
    /// ChatView is on screen; while it is not, a message from the sound
    /// engineer is flashed as a notice instead.
    var chatOpen = false
    private var sosPending = false
    private var sosTimeout: Task<Void, Never>?
    private var sosNoticeTask: Task<Void, Never>?
    private var syncShownAt = Date.distantPast
    private var syncEndTask: Task<Void, Never>?
    /// Brings the cover down if the new info never arrives.
    private var syncGiveUpTask: Task<Void, Never>?
    /// If the new info never arrives (an older desktop, a dropped
    /// frame), the cover comes down after this anyway.
    private static let syncLoadTimeout: TimeInterval = 8
    @Published var statusMessage = ""
    // True while statusMessage describes a failure rather than progress -
    // ConnectView reads it to color the message red instead of secondary.
    @Published var statusIsError = false
    // True while the credentials on screen were rejected - the one thing
    // typing into either field clears (see clearError()). Mirrors
    // Android's ConnectActivity.credentialsRejected.
    @Published var credentialsRejected = false
    @Published var isConnecting = false
    // A failure reported on the Login button itself rather than the
    // message line - "Can't Reach Server" (the socket never opened) or
    // "No Snapshot Access" (a standing permissions problem). Holds for
    // buttonResultHoldSeconds and then clears itself. Mirrors Android's
    // ConnectActivity.showButtonResult/resetButton.
    @Published var buttonResultLabel: String?
    @Published var buttonResultIsRejection = false
    @Published var auxes: [AuxBus] = []
    @Published var banks: [String] = []
    /// Mixer Control's banks as the console's surface lays them out, layer
    /// by layer - empty in the aux screens, and from a server too old to
    /// send the layout, where `banks` is all there is. See
    /// mixerDidReceiveBankLayers.
    @Published var bankLayers: [BankLayer] = []
    /// The last bank list came with the layout, which wins over the plain
    /// names in the same message.
    private var gotBankLayout = false
    /// Who has each aux open right now, by aux index, for the aux list
    /// and the mixer's aux sheet.
    @Published var auxUsers: [Int: [AuxUser]] = [:]
    /// Whether this server reports active users at all - and so knows
    /// leave_aux. An older one would answer it with an error.
    private var auxUsersSupported = false

    // This account's own banks and the console's full channel list to
    // build them from, as the custom bank editor needs them. Both are
    // replaced wholesale by every reply, so what the editor shows is
    // always what the server actually stored - including its own
    // cleaning up of it (see UserStore._clean_banks).
    @Published var customBanks: [CustomBank] = []
    @Published var bankChannels: [BankChannel] = []
    // Which bank's channels are on screen. Lives here rather than in
    // MixerView so it survives the view being rebuilt, and so the
    // opening-bank logic in mixerDidReceiveBanks has one place to write
    // it. Null only before the first bank arrives, or on a console that
    // reports none at all - there is no "All" choice any more.
    @Published var selectedBank: String?
    @Published var channels: [ChannelState] = []
    // Mixer Control's desk bank fader by fader - see MixerBackend.bankSlots.
    @Published private(set) var bankSlots: [Int?]?

    /// Mixer Control's strips where the desk has them, empty faders left
    /// empty (ChannelState.isGap).
    var mixerStrips: [ChannelState] { withGaps(channels, slots: bankSlots) }
    @Published var fineMode = false
    @Published var presetsAllowed = false
    // Gates whether the Mute button is offered at all, mirroring the
    // server's own per-user check (which still applies regardless of
    // what is drawn). True by default: an account with no explicit
    // setting, and an older server that never sends the field, both mean
    // "allowed".
    @Published var muteAllowed = true
    // Gates whether a long press on a channel name offers to relabel it
    // for this account. Like muteAllowed it only decides what is drawn -
    // the server refuses the write regardless. False by default, which
    // is also what an older server that never sends the field means.
    @Published var personalizationAllowed = false
    // The snapshot a personal label would be filed against: the one live
    // on the console now, not the account's snapshot scope. Updated from
    // every levels frame, so an account spanning several shows sees the
    // right one named after a recall. Nil until the first frame.
    @Published var liveSnapshot: String?
    // Whether this account may take the console's own channel faders,
    // mutes and pans rather than one performer's sends. Gates the choice
    // offered right after login; the server checks it again on every
    // write regardless.
    @Published var mixerControlAllowed = false
    // What each head-amp dial sweeps, in dB. Stated by the server at
    // login so a corrected range ships with the desktop rather than
    // waiting on an App Store release; HeadAmpRange is the fallback.
    @Published var gainRange = HeadAmpRange.gain
    @Published var trimRange = HeadAmpRange.trim
    // The channel whose EQ screen is open, and what that screen shows.
    // Mixer Control only. `eq` is the desk's last frame with the phone's
    // own value kept for anything it is still moving - see eqHeldUntil.
    @Published var eqChannel: Int? {
        didSet { updateLandscapeLock() }
    }
    @Published var eq: ChannelEq?

    // The same pair for the Dynamics screen, and which of its two
    // sections the strip button that opened it asked for.
    @Published var dynChannel: Int? {
        didSet { updateLandscapeLock() }
    }
    @Published var dynamics: ChannelDynamics?
    @Published var dynOpenedOnComp = true
    @Published var presets: [Preset] = []
    /// Who the open manage sheet can share with - nil until the server
    /// answers.
    @Published var shareTargets: [String]?
    /// Username to "First Last", for the share list's labels.
    @Published var shareTargetNames: [String: String] = [:]
    @Published var discoveredServers: [DiscoveredServer] = []
    // True while the session is a local demo rather than a real console.
    // Drives the DEMO badge on the mixer screen, so there is never any
    // doubt about whether moves are reaching real hardware.
    // REMOVE WITH DEMO MODE.
    @Published var isDemo = false

    // Whichever session is live. Swapped to DemoMixer.shared by
    // enterDemoMode() and back on logout or a real connect.
    // REMOVE WITH DEMO MODE: fold back to MixerClient.shared throughout.
    private var backend: MixerBackend = MixerClient.shared

    // Stashed from the form (or a saved session) at connect time so
    // mixerDidConnect knows how to log in once the socket is open, without
    // persisting the password itself anywhere. Exactly one of
    // pendingPassword/pendingToken is used per attempt.
    private var pendingUsername = ""
    private var pendingPassword = ""
    private var pendingToken: String?

    // Set while waiting for the aux list the control choice asked for, so
    // the reply is only navigated on when something actually asked for
    // it - the server pushes an aux list for other reasons too, and one
    // arriving mid-session must not throw the mixer-control screen back
    // to the picker.
    private var awaitingAuxes = false
    /// The aux list being waited for was asked for by Mixer Control's AUX,
    /// so it slides in rather than cutting - see showAux.
    private var slidingToAux = false
    /// The bank Mixer Control was on when AUX was tapped, picked again on
    /// the way back. `selectedBank` is shared with the aux screens, whose
    /// banks are named differently, so it does not survive the trip.
    private var mixerControlBank: String?

    private let mdnsDiscovery = MdnsDiscovery()

    // Written by ConnectView's @AppStorage bindings - read back here so
    // the resume path can reach the last-used server without ConnectView
    // having to drive it.
    private enum StorageKey {
        static let host = "clmix.host"
        static let port = "clmix.port"
        static let serverName = "clmix.serverName"
    }

    /// A saved session waiting for its server: resumed when discovery
    /// finds that server, or tried directly once `resumeWait` has gone by
    /// without it - a server typed in by hand is never announced, and
    /// would otherwise never be resumed. Mirrors Android's
    /// ConnectActivity.maybeResume/savedServerFallback.
    private var resumeToken: String?
    private var resumeFallbackTask: Task<Void, Never>?
    private static let resumeWait: TimeInterval = 3

    /// Where the attempt in flight is going, for the message saying it
    /// couldn't get there.
    private var pendingAddress = ""

    /// The server this phone last logged in to, recognised by its address
    /// or by the name it announces - which survives the computer being
    /// given a new IP address. ConnectView uses it to pick that server for
    /// a returning user and to tag its row "Last used".
    func isSavedServer(_ server: DiscoveredServer) -> Bool {
        let defaults = UserDefaults.standard
        let host = defaults.string(forKey: StorageKey.host) ?? ""
        let name = defaults.string(forKey: StorageKey.serverName) ?? ""
        return (!host.isEmpty && server.host == host) || (!name.isEmpty && server.id == name)
    }

    // Fulfilled once the matching preset_saved/preset_loaded reply
    // arrives, so the sheet that requested it can dismiss/confirm itself -
    // mirrors Android's PresetSaveBottomSheet/PresetLoadBottomSheet
    // dismissing from MixerActivity's onPresetSaved/onPresetLoaded.
    private var pendingPresetSaveCompletion: (() -> Void)?
    private var pendingPresetLoadCompletion: (() -> Void)?

    // How long a failure stays on the Login button before it turns back
    // into "Login" - mirrors Android's ConnectActivity.RESULT_HOLD_MS.
    private let buttonResultHoldSeconds: UInt64 = 5
    private var buttonResultTask: Task<Void, Never>?

    // Until a push agrees with what a mute tap asked for, pushes for that
    // channel's mute are ignored, so an in-flight one describing the
    // pre-tap state can't flip the button back and forth. After
    // muteConfirmTimeout without agreement the request is assumed lost -
    // the console's own state wins again. Resolved in
    // mixerDidReceiveLevels, mirroring Android's
    // ChannelAdapter.effectiveMuted (resolved on every push/rebind there).
    private struct PendingMute {
        let expected: Bool
        let sentAt: Date
    }
    private var pendingMutes: [Int: PendingMute] = [:]
    private var pendingHardMutes: [Int: PendingMute] = [:]
    // A bus's insert in/outs, keyed "channel:slot" - see toggleBusInsert.
    private var pendingInserts: [String: PendingMute] = [:]
    private let muteConfirmTimeout: TimeInterval = 2

    // The EQ screen's equivalent of pendingMutes, per value (see
    // EqKey): when the desk's own reading of it is trusted again. While a
    // handle is being dragged an in-flight echo of an older position
    // would otherwise pull it back. Mirrors Android's EqActivity.
    private var eqHeldUntil: [String: Date] = [:]
    private let eqDragHold: TimeInterval = 0.4
    private let eqToggleHold: TimeInterval = 2

    // The latest write per value, sent at most every eqWriteInterval: a
    // drag at 120 Hz would otherwise put over a hundred UDP packets a
    // second on the console's link for one handle.
    private var pendingEqWrites: [String: EqWrite] = [:]
    private var eqFlushTask: Task<Void, Never>?
    private var pendingDynWrites: [String: DynWrite] = [:]
    private var dynFlushTask: Task<Void, Never>?
    private let eqWriteInterval: UInt64 = 40_000_000

    /// The aux being mixed, resolved against the live aux list so its
    /// `stereo` flag is whatever the server last reported rather than
    /// whatever was captured when the screen was opened.
    var currentAux: AuxBus? {
        guard case .mixer(let aux) = screen else { return nil }
        return auxes.first { $0.index == aux.index } ?? aux
    }

    /// True while the socket is riding the console's own faders rather
    /// than one aux's sends.
    var isMixerMode: Bool { screen == .mixerControl }

    /// A mono aux has no pan axis, so the Pan button comes off the strip
    /// entirely - the same thing the desktop does with its pan slider.
    /// An unknown aux (an older server, or before the list arrives) is
    /// treated as stereo, which is how it always behaved.
    ///
    /// In mixer mode the panner belongs to the channel rather than to a
    /// bus, so the control is always offered: a mono channel simply
    /// reports no pan value and its button reads "Pan" with nothing to
    /// move. Full Mixer Control is the single permission covering pan,
    /// mute and level there, unlike the aux screen where mute is gated
    /// separately and pan depends on the bus being stereo.
    var panSupported: Bool {
        if isMixerMode { return true }
        return currentAux?.stereo ?? true
    }

    /// Mute and pan on the mixer-control strips are both the console's
    /// own controls, covered by Full Mixer Control itself - the aux
    /// screen's separate Mute permission does not apply there.
    var muteOffered: Bool { isMixerMode || muteAllowed }

    override init() {
        super.init()
        backend.delegate = self
    }

    func connect(host: String, port: Int, username: String, password: String) {
        leaveDemoMode()
        cancelPendingResume()
        pendingAddress = port == 8765 ? host : "\(host):\(port)"
        pendingToken = nil
        pendingUsername = username
        pendingPassword = password
        resetButton()
        isConnecting = true
        statusIsError = false
        credentialsRejected = false
        statusMessage = "Connecting..."
        backend.connect(host: host, port: port)
    }

    /// Starts a local demo session: no server, no console, no network. Goes
    /// through exactly the same connect -> login -> auxes sequence a real
    /// session does (see DemoMixer), so nothing downstream of here knows the
    /// difference.
    ///
    /// REMOVE WITH DEMO MODE.
    func enterDemoMode() {
        // Drop the outgoing backend's delegate as well as closing it: a
        // socket teardown can still deliver a didClose callback afterwards,
        // and mixerDidDisconnect would bounce the demo straight back to the
        // connect screen.
        backend.disconnect()
        backend.delegate = nil
        backend = DemoMixer.shared
        backend.delegate = self
        isDemo = true
        cancelPendingResume()

        pendingToken = nil
        pendingUsername = "demo"
        pendingPassword = "demo"
        resetButton()
        isConnecting = true
        statusIsError = false
        credentialsRejected = false
        statusMessage = "Starting demo..."
        backend.connect(host: "demo", port: 0)
    }

    /// REMOVE WITH DEMO MODE.
    private func leaveDemoMode() {
        guard isDemo else { return }
        backend.disconnect()
        backend.delegate = nil
        backend = MixerClient.shared
        backend.delegate = self
        isDemo = false
    }

    /// Reports a failure on the Login button itself: the spinner gives
    /// way to a short label, which holds briefly and then turns back into
    /// "Login" so the user can just try again. Mirrors Android's
    /// ConnectActivity.showButtonResult.
    private func showButtonResult(_ label: String, isRejection: Bool) {
        isConnecting = false
        buttonResultTask?.cancel()

        buttonResultLabel = label
        buttonResultIsRejection = isRejection

        buttonResultTask = Task { [weak self, buttonResultHoldSeconds] in
            try? await Task.sleep(nanoseconds: buttonResultHoldSeconds * 1_000_000_000)
            guard !Task.isCancelled else { return }
            self?.resetButton()
        }
    }

    private func resetButton() {
        buttonResultTask?.cancel()
        buttonResultTask = nil
        buttonResultLabel = nil
        buttonResultIsRejection = false
    }

    /// The one thing typing into either credential field does while an
    /// error is showing: clears both the message and the fields' rejected
    /// styling, without otherwise touching connection state. Mirrors
    /// Android's ConnectActivity.clearErrorOnType.
    func clearError() {
        guard credentialsRejected || statusIsError else { return }
        guard !isConnecting else { return }
        statusMessage = ""
        statusIsError = false
        credentialsRejected = false
    }

    /// Something about the form itself stops it being sent - no server
    /// chosen yet. Shown on the message line, like a server's own answer.
    func showFormError(_ message: String) {
        statusIsError = true
        credentialsRejected = false
        statusMessage = message
    }

    /// Cancel on the connect screen, while an attempt is in flight: the
    /// socket goes and the form is put back as it was. A deliberate close
    /// reports nothing (MixerClient.isClosing), and mixerDidConnect ignores
    /// a handshake that finishes after this.
    func cancelConnect() {
        guard isConnecting else { return }
        cancelPendingResume()
        backend.disconnect()
        leaveDemoMode()
        pendingToken = nil
        pendingPassword = ""
        awaitingAuxes = false
        isConnecting = false
        statusIsError = false
        credentialsRejected = false
        statusMessage = ""
        resetButton()
    }

    private func cancelPendingResume() {
        resumeToken = nil
        resumeFallbackTask?.cancel()
        resumeFallbackTask = nil
    }

    /// Silently resumes a previous session instead of making the user log
    /// in again every launch (mirrors Android's ConnectActivity.onCreate).
    /// Only runs when there's actually a saved token and a remembered
    /// server, and never tears down a live socket - so returning to the
    /// connect screen mid-session doesn't kill a perfectly good
    /// connection.
    ///
    /// Waits for discovery to find that server first, so a launch with the
    /// computer off (or on another network) does not try an address that
    /// is not there; after `resumeWait` without it, tries the saved address
    /// directly, for a server typed in by hand. Either way a failure is
    /// quiet - the form is already on screen.
    func resumeSessionIfPossible() {
        guard !backend.isConnected, !isConnecting,
              let token = SessionStore.token(),
              let host = UserDefaults.standard.string(forKey: StorageKey.host),
              !host.isEmpty,
              let port = Int(UserDefaults.standard.string(forKey: StorageKey.port) ?? "8765") else {
            return
        }

        resumeToken = token
        if let server = discoveredServers.first(where: isSavedServer) {
            resume(host: server.host, port: server.port)
            return
        }

        resumeFallbackTask?.cancel()
        resumeFallbackTask = Task { [weak self] in
            try? await Task.sleep(nanoseconds: UInt64(Self.resumeWait * 1_000_000_000))
            guard let self, !Task.isCancelled else { return }
            self.resume(host: host, port: port)
        }
    }

    private func resume(host: String, port: Int) {
        guard let token = resumeToken, !isConnecting, !backend.isConnected else { return }
        cancelPendingResume()

        pendingToken = token
        pendingPassword = ""
        pendingAddress = port == 8765 ? host : "\(host):\(port)"
        resetButton()
        isConnecting = true
        statusIsError = false
        statusMessage = "Resuming session..."
        backend.connect(host: host, port: port)
    }

    func startDiscovery() {
        mdnsDiscovery.start(delegate: self)
    }

    func stopDiscovery() {
        mdnsDiscovery.stop()
        discoveredServers = []
    }

    /// Browses again from nothing, for the connect screen's refresh.
    /// The list is emptied rather than left to be topped up: a row for a
    /// desktop that has since been shut down is exactly what a refresh
    /// is there to clear, and mDNS only reports a service going away
    /// while the browse that found it is still running.
    func restartDiscovery() {
        discoveredServers = []
        // start() tears down any browse already running, so there is no
        // stop() to pair with this.
        mdnsDiscovery.start(delegate: self)
    }

    /// The slide between Mixer Control and the AUX screens: Mixer Control
    /// sits on the left, the aux list and mixer on the right (see the
    /// transitions in CLMixApp). Only the AUX and Channels moves run in
    /// it - every other screen change is a cut, as before.
    static let slide = Animation.easeOut(duration: 0.26)

    /// Mixer Control: the console's own channel faders, pans and mutes.
    /// Where an account holding the permission lands after login.
    func enterMixerControl() {
        channels = []
        screen = .mixerControl
        backend.selectMixerControl()
        backend.requestBanks()
    }

    /// AUX in Mixer Control's menu: over to the aux list, to mix one send.
    /// Asks for the list and slides it in once it arrives (see
    /// mixerDidReceiveAuxes). The strips are left as they are, so the
    /// screen sliding away still shows them; the mixer screen clears
    /// them itself when an aux is picked.
    func showAux() {
        closeEq()
        closeDynamics()
        mixerControlBank = selectedBank
        slidingToAux = true
        awaitingAuxes = true
        backend.requestAuxes()
    }

    /// Channels, in the aux screens: slides back over to Mixer Control.
    /// The strips are left for the new channel list to replace rather
    /// than cleared, so the aux mix sliding away is not emptied on its
    /// way out.
    func showChannels() {
        tellServerLeftAux()
        // Cleared so the bank list that answers picks mixerControlBank and
        // sends it - the server still has the aux screen's bank selected.
        selectedBank = nil
        withAnimation(Self.slide) { screen = .mixerControl }
        backend.selectMixerControl()
        backend.requestBanks()
    }

    /// The server is told this phone is riding nothing, so it drops out
    /// of that aux's active users.
    private func tellServerLeftAux() {
        if auxUsersSupported { backend.leaveAux() }
    }

    func selectAux(_ aux: AuxBus) {
        channels = []
        screen = .mixer(aux)
        backend.selectAux(aux.index)
        backend.requestBanks()
    }

    /// Switches the mix being edited without leaving the mixer screen -
    /// what the aux bottom sheet does. The bank filter deliberately
    /// survives the switch, matching RemoteServer._handle (select_aux
    /// sets state["aux"] and leaves state["bank"] alone).
    func switchAux(_ aux: AuxBus) {
        guard case .mixer(let current) = screen, current.index != aux.index else { return }

        channels = []
        screen = .mixer(aux)
        backend.selectAux(aux.index)
    }

    func selectBank(_ bank: String) {
        guard bank != selectedBank else { return }
        selectedBank = bank
        backend.selectBank(bank)
    }

    func setLevel(channel: Int, db: Double) {
        backend.setLevel(channel: channel, db: db)
    }

    func setPan(channel: Int, pan: Double) {
        backend.setPan(channel: channel, pan: pan)
    }

    /// Flips the channel's mute button straight away rather than waiting
    /// for the console's echo to travel back through the desktop app's
    /// cache and the next push (~150ms at best, longer over a busy wifi) -
    /// but the server stays the authority on what's actually muted.
    /// Mirrors Android's ChannelAdapter mute-tap handling.
    func setMute(channel: Int, muted: Bool) {
        pendingMutes[channel] = PendingMute(expected: muted, sentAt: Date())
        if let index = channels.firstIndex(where: { $0.channel == channel }) {
            channels[index].muted = muted
        }
        backend.setMute(channel: channel, muted: muted)
    }

    /// A bus's HARD MUTE (the master, a group, an aux or a matrix), shown
    /// straight away and held against stale pushes the same way as Mute.
    func setHardMute(channel: Int, muted: Bool) {
        pendingHardMutes[channel] = PendingMute(expected: muted, sentAt: Date())
        if let index = channels.firstIndex(where: { $0.channel == channel }) {
            channels[index].hardMuted = muted
        }
        backend.setHardMute(channel: channel, muted: muted)
    }

    // MARK: - EQ

    /// Opens one channel's EQ full screen, on its side. The server
    /// follows each levels push with that channel's EQ from here on.
    func openEq(channel: Int) {
        guard isMixerMode else { return }
        eqHeldUntil = [:]
        pendingEqWrites = [:]
        // Shaped for the strip before anything arrives - eight bands and
        // no filters on a bus - so the screen opens on the right chips.
        eq = ChannelEq.empty(channel: channel, for: channels.first { $0.channel == channel })
        eqChannel = channel
        backend.selectEq(channel)
    }

    private func updateLandscapeLock() {
        AppDelegate.lockedToLandscape = eqChannel != nil || dynChannel != nil
    }

    // MARK: - Dynamics

    /// Opens one channel's compressor and gate full screen, on its side,
    /// with `comp` deciding which section it opens on. The server follows
    /// each levels push with that channel's dynamics from here on.
    func openDynamics(channel: Int, comp: Bool) {
        guard isMixerMode else { return }
        eqHeldUntil = [:]
        pendingDynWrites = [:]
        dynamics = ChannelDynamics(channel: channel)
        dynOpenedOnComp = comp
        dynChannel = channel
        backend.selectDynamics(channel)
    }

    func closeDynamics() {
        guard dynChannel != nil else { return }
        flushDynWrites()
        if backend.isConnected { backend.selectDynamics(nil) }
        dynChannel = nil
        dynamics = nil
    }

    /// Applies one edit on screen straight away and queues it for the
    /// desk, held against the desk's echo exactly as editEq is.
    func editDynamics(_ write: DynWrite, toggle: Bool = false) {
        guard dynChannel != nil, var current = dynamics else { return }

        let key: String
        switch write {
        case .compIn(let isIn):
            current.comp.isIn = isIn
            key = "comp_in"
        case .gateIn(let isIn):
            current.gate.isIn = isIn
            key = "gate_in"
        case .bandIn(let band, let isIn):
            current.comp.values["band_in_\(band)"] = isIn ? 1 : 0
            key = "comp_band_in_\(band)"
        case .value(let param, let value):
            if param.isComp {
                current.comp.values[param.key] = value
            } else {
                current.gate.values[param.key] = value
            }
            key = param.wireName
        }

        dynamics = current
        eqHeldUntil["dyn:" + key] = Date().addingTimeInterval(toggle ? eqToggleHold : eqDragHold)
        pendingDynWrites[key] = write

        if toggle {
            flushDynWrites()
        } else if dynFlushTask == nil {
            dynFlushTask = Task { [weak self, eqWriteInterval] in
                try? await Task.sleep(nanoseconds: eqWriteInterval)
                guard !Task.isCancelled else { return }
                self?.flushDynWrites()
            }
        }
    }

    func flushDynWrites() {
        dynFlushTask?.cancel()
        dynFlushTask = nil

        guard let channel = dynChannel else {
            pendingDynWrites = [:]
            return
        }

        let writes = pendingDynWrites.values
        pendingDynWrites = [:]
        for write in writes { backend.setDynamics(channel: channel, write) }
    }

    func closeEq() {
        guard eqChannel != nil else { return }
        flushEqWrites()
        if backend.isConnected { backend.selectEq(nil) }
        eqChannel = nil
        eq = nil
    }

    /// Applies one edit on screen straight away and queues it for the
    /// desk. `toggle` holds it longer: a tap has no further movement
    /// coming to refresh the hold, as a drag does.
    func editEq(_ write: EqWrite, toggle: Bool = false) {
        guard eqChannel != nil, var current = eq else { return }

        let key = EqKey.of(write)

        func band(_ n: Int, _ change: (inout EqBand) -> Void) {
            guard (1...current.bands.count).contains(n) else { return }
            change(&current.bands[n - 1])
        }

        switch write {
        case .eqIn(let isIn): current.eqIn = isIn
        case .bandOn(let n, let on): band(n) { $0.on = on }
        case .freq(let n, let hz): band(n) { $0.freq = hz }
        case .gain(let n, let db): band(n) { $0.gain = db }
        case .q(let n, let q): band(n) { $0.q = q }
        case .filterIn(let lo, let isIn):
            if lo { current.loFilter.isIn = isIn } else { current.hiFilter.isIn = isIn }
        case .filterFreq(let lo, let hz):
            if lo { current.loFilter.freq = hz } else { current.hiFilter.freq = hz }
        }

        eq = current
        eqHeldUntil[key] = Date().addingTimeInterval(toggle ? eqToggleHold : eqDragHold)
        pendingEqWrites[key] = write

        if toggle {
            flushEqWrites()
        } else if eqFlushTask == nil {
            eqFlushTask = Task { [weak self, eqWriteInterval] in
                try? await Task.sleep(nanoseconds: eqWriteInterval)
                guard !Task.isCancelled else { return }
                self?.flushEqWrites()
            }
        }
    }

    /// Sends everything still waiting - at the end of a drag, so the last
    /// position is never left stranded on the phone.
    func flushEqWrites() {
        eqFlushTask?.cancel()
        eqFlushTask = nil

        guard let channel = eqChannel else {
            pendingEqWrites = [:]
            return
        }

        let writes = pendingEqWrites.values
        pendingEqWrites = [:]
        for write in writes { backend.setEq(channel: channel, write) }
    }

    // The channel's input stage. Only ever reachable from the
    // mixer-control strips: a head amp feeds every mix and the recording
    // at once, and the server refuses these outright on an aux socket.
    func setGain(channel: Int, gain: Double) {
        backend.setGain(channel: channel, gain: gain)
    }

    func setTrim(channel: Int, trim: Double) {
        backend.setTrim(channel: channel, trim: trim)
    }

    func setDelay(channel: Int, delayMs: Double) {
        backend.setDelay(channel: channel, delayMs: delayMs)
    }

    func setDelayOn(channel: Int, on: Bool) {
        backend.setDelayOn(channel: channel, on: on)
    }

    func setInsert(channel: Int, slot: String, param: String, value: Any) {
        backend.setInsert(channel: channel, slot: slot, param: param, value: value)
    }

    /// A bus's INS A / INS B ("A"/"B"): in or out and nothing more - no
    /// head amp on the return - so a tap flips it on the spot, held
    /// against stale pushes the same way as Mute.
    func toggleBusInsert(channel: Int, slot: String) {
        guard let index = channels.firstIndex(where: { $0.channel == channel }) else { return }
        let current = (slot == "A" ? channels[index].insertA : channels[index].insertB)?.inOn == true
        let target = !current
        pendingInserts["\(channel):\(slot)"] = PendingMute(expected: target, sentAt: Date())
        if slot == "A" {
            channels[index].insertA = InsertState(inOn: target)
        } else {
            channels[index].insertB = InsertState(inOn: target)
        }
        backend.setInsert(channel: channel, slot: slot, param: "in", value: target)
    }

    func setFineDelay(channel: Int, samples: Int) {
        backend.setFineDelay(channel: channel, samples: samples)
    }

    func setPhantom(channel: Int, phantom: Bool) {
        backend.setPhantom(channel: channel, phantom: phantom)
    }

    func setAltGain(channel: Int, gain: Double) {
        backend.setAltGain(channel: channel, gain: gain)
    }

    func setAltPhantom(channel: Int, phantom: Bool) {
        backend.setAltPhantom(channel: channel, phantom: phantom)
    }

    func setAltIn(channel: Int, altIn: Bool) {
        backend.setAltIn(channel: channel, altIn: altIn)
    }

    func setPhase(channel: Int, phase: Int) {
        backend.setPhase(channel: channel, phase: phase)
    }

    func setName(channel: Int, name: String) {
        backend.setName(channel: channel, name: name)
    }

    /// Labels one channel for this account alone - nothing is renamed on
    /// the console. An empty name clears the label and brings the
    /// console's own name back on the next push.
    ///
    /// No optimistic update, unlike setMute above: the next levels frame
    /// is ~150ms away and already carries the new name, and a label is
    /// not something a finger is holding and watching.
    func setPersonalName(channel: Int, name: String) {
        backend.setPersonalName(channel: channel, name: name)
    }

    /// This account's own banks, and the channels to pick from.
    /// Personalization accounts only - the editor is not offered to
    /// anyone else (see MixerView), and the server refuses it anyway.
    func requestCustomBanks() {
        backend.requestCustomBanks()
    }


    // MARK: - Bank edit mode (the pencil under the bank grid)

    /// Saves sent from edit mode and not yet answered. Replies to all but
    /// the last are stale when they land and must not overwrite the newer
    /// set already on screen. Mirrors Android's MixerActivity.
    private var pendingBankSaves = 0

    /// Applies a whole set on screen straight away and sends it, so a run
    /// of quick edits each builds on the last rather than on whatever the
    /// server last said.
    private func applyBankEdit(_ banks: [CustomBank]) {
        customBanks = banks
        self.banks = banks.map(\.name)
        pendingBankSaves += 1
        backend.saveCustomBanks(banks)
    }

    /// Adds an empty bank at the end and moves onto it. Returns why it
    /// could not, for the caller to show.
    func createBank(named raw: String) -> String? {
        let name = raw.trimmingCharacters(in: .whitespaces)

        if name.isEmpty { return "A bank needs a name." }
        if customBanks.count >= 32 { return "That's the most banks you can have (32)." }
        if customBanks.contains(where: { $0.name.caseInsensitiveCompare(name) == .orderedSame }) {
            return "There is already a bank called \"\(name)\"."
        }

        applyBankEdit(customBanks + [CustomBank(name: String(name.prefix(32)), channels: [])])
        selectBank(String(name.prefix(32)))
        return nil
    }

    /// Renames a bank in place, so it keeps its spot, and stays the one
    /// on screen under its new name. An empty name or the same one is a
    /// no-op; returns why it could not, for the caller to show.
    func renameBank(from old: String, to raw: String) -> String? {
        let name = String(raw.trimmingCharacters(in: .whitespaces).prefix(32))

        if name.isEmpty || name == old { return nil }
        // Itself left out, so "drums" can become "Drums".
        if customBanks.contains(where: {
            $0.name != old && $0.name.caseInsensitiveCompare(name) == .orderedSame
        }) {
            return "There is already a bank called \"\(name)\"."
        }

        applyBankEdit(customBanks.map {
            $0.name == old ? CustomBank(name: name, channels: $0.channels) : $0
        })

        // The server drops a selection whose name has just gone, so the
        // new name is picked again here.
        selectedBank = name
        backend.selectBank(name)
        return nil
    }

    /// Takes the bank out of the list. If it was the one on screen, the
    /// first bank left takes its place - or none, when it was the last.
    func deleteBank(named name: String) {
        let updated = customBanks.filter { $0.name != name }
        guard updated.count != customBanks.count else { return }

        applyBankEdit(updated)

        if selectedBank == name {
            selectedBank = updated.first?.name
            backend.selectBank(selectedBank)
        }
    }

    /// [to] is an insertion point: 0 is before the first bank and
    /// count is after the last.
    func moveBank(from: Int, to: Int) {
        guard customBanks.indices.contains(from), to != from, to != from + 1 else { return }

        var updated = customBanks
        let moving = updated.remove(at: from)
        updated.insert(moving, at: to > from ? to - 1 : to)
        applyBankEdit(updated)
    }

    /// Moves a strip in the bank on screen to the insertion point [to]
    /// among the strips as they are shown.
    func moveChannel(from: Int, to: Int) {
        guard let name = selectedBank,
              let bank = customBanks.first(where: { $0.name == name }),
              channels.indices.contains(from),
              to != from, to != from + 1 else { return }

        let moving = channels[from].channel
        // Nil when it goes after the last strip.
        let before = to < channels.count ? channels[to].channel : nil

        var order = bank.channels
        guard let at = order.firstIndex(of: moving) else { return }
        order.remove(at: at)
        let insertAt = before.flatMap { order.firstIndex(of: $0) } ?? order.count
        order.insert(moving, at: insertAt)

        // On screen ahead of the push that confirms it, so the strip
        // lands where it was let go instead of jumping back first.
        var strips = channels
        let strip = strips.remove(at: from)
        strips.insert(strip, at: to > from ? to - 1 : to)
        channels = strips

        applyBankEdit(customBanks.map {
            $0.name == name ? CustomBank(name: name, channels: order) : $0
        })
    }

    /// A tick adds the channel at the end of the bank; an untick takes it
    /// out wherever it was. Order is the drag's job.
    func setChannel(_ channel: Int, inBank name: String, included: Bool) {
        let updated = customBanks.map { bank -> CustomBank in
            guard bank.name == name else { return bank }
            if included {
                return bank.channels.contains(channel)
                    ? bank : CustomBank(name: name, channels: bank.channels + [channel])
            }
            return CustomBank(name: name, channels: bank.channels.filter { $0 != channel })
        }

        if updated != customBanks { applyBankEdit(updated) }
    }

    func requestPresets() {
        backend.requestPresets()
    }

    /// No answer within this long and the SOS is reported as not
    /// delivered: the connection is down, or the desktop doesn't know SOS.
    private static let sosReplyTimeoutSeconds: UInt64 = 6

    func requestChatHistory() {
        backend.requestChatHistory()
    }

    func sendChat(text: String) {
        backend.sendChat(text: text)
    }

    func requestProfile() {
        backend.requestProfile()
    }

    func updateProfile(firstName: String?, lastName: String?, username: String?,
                       newPassword: String?, currentPassword: String?,
                       completion: @escaping (Bool, String?) -> Void) {
        pendingProfileCompletion = completion
        backend.updateProfile(firstName: firstName, lastName: lastName, username: username,
                              newPassword: newPassword, currentPassword: currentPassword)
    }

    func setLeaderColor(_ hex: String, completion: @escaping (Bool, String?) -> Void) {
        pendingProfileCompletion = completion
        backend.setLeaderColor(hex)
    }

    func setProfilePicture(_ base64: String?, completion: @escaping (Bool, String?) -> Void) {
        pendingProfileCompletion = completion
        backend.setProfilePicture(base64)
    }

    func sendSos(reason: String) {
        sosPending = true
        sosTimeout?.cancel()
        sosTimeout = Task { @MainActor [weak self] in
            try? await Task.sleep(nanoseconds: Self.sosReplyTimeoutSeconds * 1_000_000_000)
            guard let self, !Task.isCancelled, self.sosPending else { return }
            self.finishSos("SOS not delivered - find the sound engineer")
        }
        backend.sendSos(reason: reason)
    }

    private func finishSos(_ notice: String) {
        sosPending = false
        sosTimeout?.cancel()
        flashNotice(notice)
    }

    /// Shows `notice` near the top of the mixer screen for a few
    /// seconds - SosNotice draws it.
    private func flashNotice(_ notice: String) {
        sosNotice = notice
        sosNoticeTask?.cancel()
        sosNoticeTask = Task { @MainActor [weak self] in
            try? await Task.sleep(nanoseconds: 4_000_000_000)
            guard !Task.isCancelled else { return }
            self?.sosNotice = nil
        }
    }

    func savePreset(name: String, onSaved: @escaping () -> Void) {
        pendingPresetSaveCompletion = onSaved
        backend.savePreset(name: name)
    }

    // The owner's alone. The server answers each with a fresh list,
    // which is what the sheets redraw from.
    func deletePreset(_ preset: Preset) {
        backend.deletePreset(id: preset.serverID)
    }

    func setPresetPublic(_ preset: Preset, isPublic: Bool) {
        backend.setPresetPublic(id: preset.serverID, isPublic: isPublic)
    }

    func sharePreset(_ preset: Preset, users: [String]) {
        backend.sharePreset(id: preset.serverID, users: users)
    }

    func requestShareTargets(for preset: Preset) {
        shareTargets = nil
        backend.requestShareTargets(id: preset.serverID)
    }

    func loadPreset(_ preset: Preset, onLoaded: @escaping () -> Void) {
        pendingPresetLoadCompletion = onLoaded
        backend.loadPreset(preset)
    }

    /// Revokes the session server-side and drops the saved token before
    /// disconnecting, so the connect screen comes back genuinely logged
    /// out rather than silently resuming on its next appearance.
    func logout() {
        cancelPendingResume()
        // logout() closes the socket itself, once the revocation has
        // actually gone out on it.
        backend.logout(token: SessionStore.token())

        // A demo session has no token to revoke, and the one in the Keychain
        // (if any) belongs to a real session started before the demo - so
        // leaving a demo must not log the user out of that. REMOVE WITH
        // DEMO MODE: the guard goes, the clear() stays.
        if !isDemo {
            SessionStore.clear()
        }
        leaveDemoMode()

        MeterCenter.shared.clear()

        pendingToken = nil
        pendingUsername = ""
        pendingPassword = ""
        channels = []
        auxes = []
        banks = []
        bankLayers = []
        gotBankLayout = false
        auxUsers = [:]
        auxUsersSupported = false
        selectedBank = nil
        mixerControlBank = nil
        pendingBankSaves = 0
        presetsAllowed = false
        muteAllowed = true
        personalizationAllowed = false
        liveSnapshot = nil
        mixerControlAllowed = false
        gainRange = HeadAmpRange.gain
        trimRange = HeadAmpRange.trim
        eqFlushTask?.cancel()
        eqFlushTask = nil
        pendingEqWrites = [:]
        eqChannel = nil
        eq = nil
        dynFlushTask?.cancel()
        dynFlushTask = nil
        pendingDynWrites = [:]
        dynChannel = nil
        dynamics = nil
        awaitingAuxes = false
        slidingToAux = false
        presets = []
        shareTargets = nil
        profile = nil
        pendingProfileCompletion = nil
        chatPictures = [:]
        picturesRequested = []
        isConnecting = false
        statusIsError = false
        credentialsRejected = false
        statusMessage = ""
        resetButton()
        screen = .connect
    }
}

extension AppModel: MixerClientDelegate {
    func mixerDidReceiveProfile(_ profile: AccountProfile?) {
        self.profile = profile
    }

    func mixerDidReceiveProfileResult(ok: Bool, message: String?) {
        let completion = pendingProfileCompletion
        pendingProfileCompletion = nil
        completion?(ok, message)
    }

    func mixerDidReceiveChatHistory(_ messages: [ChatMessage]) {
        chatMessages = messages
        fetchChatPictures()
    }

    func mixerDidReceivePicture(user: String, picture: Data?) {
        picturesRequested.insert(user)
        chatPictures[user] = .some(picture)
    }

    /// Asks for the pictures of chat senders not yet known. Only a
    /// desktop with profiles has any to give.
    private func fetchChatPictures() {
        guard profile != nil else { return }
        var seen = Set<String>()
        let missing = chatMessages.compactMap(\.user).filter {
            !picturesRequested.contains($0) && seen.insert($0).inserted
        }
        guard !missing.isEmpty else { return }
        picturesRequested.formUnion(missing)
        backend.requestPictures(users: missing)
    }

    func mixerDidReceiveChat(_ message: ChatMessage) {
        guard !chatMessages.contains(where: { $0.id == message.id }) else { return }
        chatMessages.append(message)
        if chatMessages.count > 300 { chatMessages.removeFirst() }
        fetchChatPictures()

        // Chat closed: the sound engineer's words still reach the
        // performer.
        if message.isTech && !chatOpen {
            // Under the name the desktop chats as, which it can change.
            let name = message.name.isEmpty ? "Sound Tech" : message.name
            flashNotice("\(name): \(message.text)")
        }
    }

    func mixerDidReceiveSosOptions(_ options: [SosOption]?) {
        sosOptions = options ?? SosOption.builtIn
    }

    func mixerDidReceiveSosAlerts(_ alerts: [SosAlert]) {
        sosAlerts = alerts
    }

    func mixerDidReceiveSosAlert(_ alert: SosAlert) {
        // Asking again updates the one already open, in its place.
        if let index = sosAlerts.firstIndex(where: { $0.id == alert.id }) {
            sosAlerts[index] = alert
        } else {
            sosAlerts.append(alert)
        }
    }

    func mixerDidClearSos(id: Int, by: String) {
        // Gone already if this phone cleared it; otherwise say who did.
        guard let index = sosAlerts.firstIndex(where: { $0.id == id }) else { return }
        sosAlerts.remove(at: index)
        flashNotice("SOS cleared by \(by.isEmpty ? "another sound tech" : by)")
    }

    /// Clear on the SOS cover: gone here at once, and from every other
    /// sound tech's phone and the desktop through the server.
    func clearSos(_ alert: SosAlert) {
        sosAlerts.removeAll { $0.id == alert.id }
        backend.clearSos(id: alert.id)
    }

    func mixerDidSendSos() {
        guard sosPending else { return }
        finishSos("SOS sent - the sound engineer has been notified")
    }

    func mixerDidFailSos(message: String) {
        finishSos(
            message.hasPrefix("unknown action")
                ? "SOS not delivered - CLMix on the computer needs updating"
                : message
        )
    }

    func mixerDidConnect() {
        // Cancelled while the handshake was still going.
        guard isConnecting else {
            backend.disconnect()
            return
        }
        if let pendingToken {
            statusMessage = "Resuming session..."
            backend.login(token: pendingToken)
        } else {
            statusMessage = "Logging in..."
            backend.login(username: pendingUsername, password: pendingPassword)
        }
    }

    /// A resync over a LAN can finish in a few milliseconds; the cover
    /// stays up at least this long once shown, so it reads as a message
    /// rather than a flicker.
    private static let minSyncShown: TimeInterval = 0.8

    /// The desktop's resync, announced by the server. Starting, it has
    /// dropped whatever this phone had selected, so the app goes back to
    /// its first screen after login - Mixer Control for an account holding
    /// it, the aux list otherwise - and the cover goes up over it.
    /// Finishing, the cover comes down and that screen asks again for what
    /// it shows: the aux list, since aux names may have changed, or mixer
    /// mode and its banks.
    /// Mirrors Android's ServerSync.
    func mixerDidReceiveSync(_ syncing: Bool) {
        guard screen != .connect else { return }

        if syncing {
            syncEndTask?.cancel()
            syncEndTask = nil
            syncGiveUpTask?.cancel()
            syncGiveUpTask = nil
            syncLoading = false

            // Where it lands depends on where it was: Mixer Control stays
            // on Mixer Control - the console's own channels are still its
            // own after a resync - while an aux mixer goes back to the
            // aux list, since that aux may have been renamed or hidden.
            let stayOnMixerControl = screen == .mixerControl

            if !serverSyncing {
                serverSyncing = true
                syncShownAt = Date()
            }

            closeEq()
            closeDynamics()
            channels = []
            banks = []
            bankLayers = []
            selectedBank = nil
            mixerControlBank = nil
            awaitingAuxes = false
            slidingToAux = false
            MeterCenter.shared.clear()
            screen = stayOnMixerControl ? .mixerControl : .auxList
            return
        }

        guard serverSyncing, !syncLoading, syncEndTask == nil else { return }

        let wait = max(0, Self.minSyncShown - Date().timeIntervalSince(syncShownAt))
        syncEndTask = Task { [weak self] in
            try? await Task.sleep(nanoseconds: UInt64(wait * 1_000_000_000))
            guard let self, !Task.isCancelled else { return }

            self.syncEndTask = nil

            // The cover stays up until the screen has its new info -
            // see syncDataArrived - so nothing is touched while it still
            // shows the old layout.
            self.syncLoading = true
            self.syncGiveUpTask = Task { [weak self] in
                try? await Task.sleep(nanoseconds: UInt64(Self.syncLoadTimeout * 1_000_000_000))
                guard let self, !Task.isCancelled else { return }
                self.endSync()
            }

            if self.screen == .auxList {
                self.backend.requestAuxes()
            } else if self.screen == .mixerControl {
                // The resync dropped mixer mode along with everything
                // else this phone had selected.
                self.backend.selectMixerControl()
                self.backend.requestBanks()
            }
        }
    }

    /// The screen's new info is here: the cover can come down.
    private func syncDataArrived(for arrived: AppScreen) {
        guard syncLoading, screen == arrived else { return }
        endSync()
    }

    private func endSync() {
        syncEndTask?.cancel()
        syncEndTask = nil
        syncGiveUpTask?.cancel()
        syncGiveUpTask = nil
        syncLoading = false
        serverSyncing = false
    }

    func mixerDidDisconnect() {
        // Don't talk over a failure that just closed this socket itself -
        // the message line or the button is already reporting it, and
        // this callback arrives right behind that close. Mirrors
        // Android's ConnectActivity.onDisconnected.
        if statusIsError || buttonResultLabel != nil { return }

        MeterCenter.shared.clear()

        let wasMidSession = screen != .connect
        // The next connection may be another account, or another desk.
        chatMessages = []
        profile = nil
        chatPictures = [:]
        picturesRequested = []
        eqChannel = nil
        eq = nil
        dynChannel = nil
        dynamics = nil
        awaitingAuxes = false
        isConnecting = false
        statusMessage = wasMidSession ? "Disconnected" : ""
        credentialsRejected = false
        screen = .connect
    }

    func mixerDidFail(message: String) {
        // Still on the connect screen means this is part of the login
        // flow rather than a mid-session hiccup on the mixer/aux list -
        // mirrors Android's ConnectActivity owning onConnectionFailed/
        // onError only until it navigates away.
        let stillConnecting = screen == .connect

        // Whatever went wrong, the aux list this was waiting on is not
        // coming - leaving the flag set would let some later push
        // navigate a screen that never asked to be navigated.
        awaitingAuxes = false

        if !backend.isConnected {
            if stillConnecting {
                // The socket never opened at all - bad address, server not
                // running, wrong network. The specific cause isn't
                // actionable from here, so the button says so plainly for
                // a moment and then offers itself again. Mirrors
                // Android's onConnectionFailed.
                if pendingToken != nil {
                    // A resume the user never asked for fails quietly -
                    // the form is already on screen.
                    pendingToken = nil
                    isConnecting = false
                    statusMessage = ""
                    statusIsError = false
                    credentialsRejected = false
                    return
                }
                // The button says it in two words for a moment; the line
                // above the fields keeps the longer version, with what to
                // check, until the next attempt or a keystroke.
                credentialsRejected = false
                showButtonResult("Can't Reach Server", isRejection: false)
                statusIsError = true
                statusMessage = "Couldn't reach \(pendingAddress). Make sure CLMix is open "
                    + "on the computer and that this phone is on the same Wi-Fi."
            } else {
                MeterCenter.shared.clear()
                eqChannel = nil
                eq = nil
                dynChannel = nil
                dynamics = nil
                isConnecting = false
                statusIsError = true
                statusMessage = "Disconnected"
                screen = .connect
            }
            return
        }

        if stillConnecting {
            // Connected and logged in, but the next step - fetching the
            // aux list - came back rejected.
            if message == MixerClient.snapshotDenied {
                // A standing permissions problem, not a transient
                // failure: this account is scoped to a different snapshot
                // than the one live on the console right now. Called out
                // on the button, since retrying as-is will fail the same
                // way.
                credentialsRejected = false
                showButtonResult("No Snapshot Access", isRejection: true)
                statusIsError = true
                statusMessage = "This account can't use the snapshot loaded on the console "
                    + "right now. Ask the sound engineer to give it access."
            } else {
                // Anything else the server rejected is a full sentence
                // already, and too long for the button - it goes on the
                // message line instead.
                isConnecting = false
                statusIsError = true
                credentialsRejected = false
                statusMessage = message
            }
            backend.disconnect()
            return
        }

        // A preset request that will now never get its reply must not
        // leave the sheet that asked for it stuck on "Saving..." forever -
        // every preset rejection ("Preset not found", "Not permitted for
        // presets", "No aux selected") arrives here as a plain error.
        pendingPresetSaveCompletion?()
        pendingPresetSaveCompletion = nil
        pendingPresetLoadCompletion?()
        pendingPresetLoadCompletion = nil

        // A mid-session protocol error (e.g. "not permitted for this
        // aux") - shown in place, without navigating away or dropping the
        // connection.
        statusIsError = true
        statusMessage = message
    }

    func mixerDidReceiveLoginResult(ok: Bool, message: String?, token: String?) {
        // An answer to an attempt that was cancelled meanwhile.
        guard isConnecting else { return }
        isConnecting = false

        if ok {
            // Felt as well as seen: the phone is usually in a hand at the
            // console, with eyes on the desk rather than the screen.
            UINotificationFeedbackGenerator().notificationOccurred(.success)

            // The password has done its job - don't keep it in memory for
            // the rest of the app's lifetime when the token supersedes it.
            pendingPassword = ""
            pendingToken = nil

            if let token {
                SessionStore.save(token)
            }

            statusIsError = false
            credentialsRejected = false
            statusMessage = "Connected"
            presetsAllowed = backend.presetsAllowed
            muteAllowed = backend.muteAllowed
            personalizationAllowed = backend.personalizationAllowed
            mixerControlAllowed = backend.mixerControlAllowed
            gainRange = backend.gainRange
            trimRange = backend.trimRange

            // An account holding Full Mixer Control starts on it, with
            // the aux screens behind its menu's AUX; everyone else goes
            // straight on to the aux list.
            if mixerControlAllowed {
                enterMixerControl()
            } else {
                awaitingAuxes = true
                backend.requestAuxes()
            }
            return
        }

        let wasTokenAttempt = pendingToken != nil
        pendingToken = nil

        if wasTokenAttempt {
            // The saved session is no longer valid - it aged past the
            // server's SESSION_TTL_SECONDS, was revoked, or the desktop
            // app restarted since it was issued. Nothing on screen for the
            // user to correct, so this doesn't mark the fields - just
            // drop the dead token and fall back to the ordinary login
            // form already on screen.
            SessionStore.clear()
            statusIsError = false
            credentialsRejected = false
            statusMessage = ""
        } else {
            statusIsError = true
            credentialsRejected = true
            statusMessage = message ?? "Invalid username or password"
        }

        backend.disconnect()
    }

    func mixerDidReceiveAuxes(_ auxes: [AuxBus]) {
        self.auxes = auxes
        syncDataArrived(for: .auxList)

        // The list is kept whenever it arrives, since the mixer screen's
        // aux sheet reads it - but only a screen that asked for it is
        // carried forward by it.
        guard awaitingAuxes else { return }
        awaitingAuxes = false
        if slidingToAux {
            slidingToAux = false
            withAnimation(Self.slide) { screen = .auxList }
        } else {
            screen = .auxList
        }
        tellServerLeftAux()
    }

    func mixerDidReceiveAuxUsers(_ byAux: [Int: [AuxUser]]) {
        auxUsersSupported = true
        auxUsers = byAux
    }

    /// Mixer Control's surface layout. Picks the opening bank among the
    /// ones with strips on - a bank with none is listed but cannot be
    /// opened. Mirrors Android's MixerControlActivity.
    func mixerDidReceiveBankLayers(_ layers: [BankLayer]) {
        gotBankLayout = true
        bankLayers = layers

        let usable = layers.flatMap(\.banks).filter { $0.inputs > 0 }

        guard let first = usable.first else {
            if selectedBank != nil {
                selectedBank = nil
                backend.selectBank(nil)
            }
            return
        }

        let wanted = selectedBank ?? mixerControlBank
        mixerControlBank = nil
        let bank = usable.first(where: { $0.id == wanted }) ?? first

        if bank.id != selectedBank {
            selectedBank = bank.id
            backend.selectBank(bank.id)
        }
    }

    /// No synthetic "All" entry: every channel at once is a whole
    /// console's worth of strips, faders and meters for a phone that can
    /// show a dozen - the same reason the desktop dropped its own All
    /// button. The console's banks are the only choices. Mirrors
    /// Android's MixerActivity.onBanks.
    func mixerDidReceiveBanks(_ banks: [String]) {
        // Taken before the check below, so a stale list cannot leave it
        // set for the next one, which may come without a layout.
        let handledByLayout = gotBankLayout
        gotBankLayout = false

        // Same as above: stale while a newer edit is still in flight.
        if pendingBankSaves > 0 { return }

        self.banks = banks

        // Already handled, from the layout in the same message.
        if handledByLayout { return }
        bankLayers = []

        if banks.isEmpty {
            // A console that reports no banks at all: fall back to every
            // channel rather than leaving the operator with an empty
            // screen. A fallback, not a choice - there is still nothing
            // to pick.
            if selectedBank != nil {
                selectedBank = nil
                backend.selectBank(nil)
            }
            return
        }

        // Whatever was showing before, else the console's own first
        // bank. Nothing selects itself here, so the opening bank has to
        // be asked for explicitly.
        let bank = selectedBank.flatMap { banks.contains($0) ? $0 : nil } ?? banks[0]

        if bank != selectedBank {
            selectedBank = bank
            backend.selectBank(bank)
        }
    }

    // Straight through to the meter views, deliberately not into any
    // @Published property - see MeterCenter for why.
    func mixerDidReceiveMeters(sequence: Int64, meters: [Int: MeterLevels]) {
        MeterCenter.shared.publish(sequence: sequence, frame: meters)
    }

    func mixerDidReceiveLevels(aux: Int, channels: [ChannelState]) {
        switch screen {
        case .mixerControl:
            // Anything still arriving for a bus belongs to the aux
            // screen - most likely a frame already in flight when the
            // socket switched modes, which would otherwise paint send
            // levels onto these console faders for one frame.
            guard aux == MixerClient.mixerAux else { return }
            syncDataArrived(for: .mixerControl)
            if bankSlots != backend.bankSlots { bankSlots = backend.bankSlots }
        case .mixer(let currentAux):
            guard currentAux.index == aux else { return }
        default:
            return
        }

        // Assigned only when it actually moved. A levels frame arrives
        // ~7x a second whether or not anything on the console changed,
        // and writing an unchanged value to an @Published property still
        // tells every view observing this model to rebuild - which, for a
        // screen made of a dozen channel strips, is most of a frame's
        // budget spent arriving back where it started. Same reason
        // `channels` is compared below. Nothing on Android needed this:
        // the RecyclerView adapter is handed the new list and diffs it
        // itself.
        if liveSnapshot != backend.liveSnapshot {
            liveSnapshot = backend.liveSnapshot
        }

        // A bank switch (or aux switch) can drop channels that still have
        // a tap awaiting confirmation - without pruning, a stale entry
        // would sit here suppressing that channel's real state if it ever
        // came back. Mirrors Android's pendingMutes.retainAll.
        let newChannelSet = Set(channels.map(\.channel))
        pendingMutes = pendingMutes.filter { newChannelSet.contains($0.key) }
        pendingHardMutes = pendingHardMutes.filter { newChannelSet.contains($0.key) }
        pendingInserts = pendingInserts.filter {
            guard let channel = Int($0.key.split(separator: ":")[0]) else { return false }
            return newChannelSet.contains(channel)
        }

        let now = Date()
        let resolved = channels.map { channel in
            var held = channel

            if let pending = pendingMutes[channel.channel] {
                let confirmed = channel.muted == pending.expected
                let timedOut = now.timeIntervalSince(pending.sentAt) >= muteConfirmTimeout

                if confirmed || timedOut {
                    pendingMutes.removeValue(forKey: channel.channel)
                } else {
                    held.muted = pending.expected
                }
            }

            // The same for a bus's HARD MUTE.
            if let pending = pendingHardMutes[channel.channel] {
                let confirmed = (channel.hardMuted == true) == pending.expected
                let timedOut = now.timeIntervalSince(pending.sentAt) >= muteConfirmTimeout

                if confirmed || timedOut {
                    pendingHardMutes.removeValue(forKey: channel.channel)
                } else {
                    held.hardMuted = pending.expected
                }
            }

            // And a bus's insert in/outs.
            for slot in ["A", "B"] {
                guard let pending = pendingInserts["\(channel.channel):\(slot)"] else { continue }
                let reported = (slot == "A" ? channel.insertA : channel.insertB)?.inOn == true
                let timedOut = now.timeIntervalSince(pending.sentAt) >= muteConfirmTimeout

                if reported == pending.expected || timedOut {
                    pendingInserts.removeValue(forKey: "\(channel.channel):\(slot)")
                } else if slot == "A" {
                    held.insertA = InsertState(inOn: pending.expected)
                } else {
                    held.insertB = InsertState(inOn: pending.expected)
                }
            }

            return held
        }

        if resolved != self.channels {
            self.channels = resolved
        }
    }

    func mixerDidReceiveCustomBanks(banks: [CustomBank], channels: [BankChannel]) {
        bankChannels = channels

        // The answer to an edit that a newer one has since overtaken -
        // the set on screen is already the newer one.
        if pendingBankSaves > 0 { pendingBankSaves -= 1 }
        if pendingBankSaves > 0 { return }

        customBanks = banks
    }

    func mixerDidReceivePresets(_ presets: [Preset]) {
        self.presets = presets
    }

    func mixerDidReceiveShareTargets(_ users: [String], names: [String: String]) {
        shareTargetNames = names
        shareTargets = users
    }

    func mixerDidSavePreset(_ name: String) {
        pendingPresetSaveCompletion?()
        pendingPresetSaveCompletion = nil
    }

    func mixerDidLoadPreset(_ name: String) {
        pendingPresetLoadCompletion?()
        pendingPresetLoadCompletion = nil
    }

    /// The Dynamics screen's version of mixerDidReceiveEq below.
    func mixerDidReceiveDynamics(_ incoming: ChannelDynamics) {
        guard let channel = dynChannel, incoming.channel == channel else { return }

        let local = dynamics ?? ChannelDynamics(channel: channel)
        let now = Date()
        func held(_ key: String) -> Bool { (eqHeldUntil["dyn:" + key] ?? .distantPast) > now }

        func merge(_ from: DynSection, _ mine: DynSection, prefix: String) -> DynSection {
            var merged = from
            if held(prefix + "in") { merged.isIn = mine.isIn }
            for (key, value) in mine.values where held(prefix + key) {
                merged.values[key] = value
            }
            return merged
        }

        var merged = incoming
        merged.comp = merge(incoming.comp, local.comp, prefix: "comp_")
        merged.gate = merge(incoming.gate, local.gate, prefix: "gate_")

        if merged != dynamics { dynamics = merged }
    }

    /// Folds a frame from the desk into what the EQ screen shows, keeping
    /// the phone's own value for anything it is still holding.
    func mixerDidReceiveEq(_ incoming: ChannelEq) {
        guard let channel = eqChannel, incoming.channel == channel else { return }

        let local = eq ?? ChannelEq(channel: channel)
        let now = Date()
        func held(_ key: String) -> Bool { (eqHeldUntil[key] ?? .distantPast) > now }

        var merged = incoming
        merged.eqIn = held(EqKey.eqIn) ? local.eqIn : incoming.eqIn

        for index in merged.bands.indices {
            let n = merged.bands[index].band
            guard let mine = local.bands.first(where: { $0.band == n }) else { continue }
            if held(EqKey.band("on", n)) { merged.bands[index].on = mine.on }
            if held(EqKey.band("freq", n)) { merged.bands[index].freq = mine.freq }
            if held(EqKey.band("gain", n)) { merged.bands[index].gain = mine.gain }
            if held(EqKey.band("q", n)) { merged.bands[index].q = mine.q }
        }

        if held(EqKey.loIn) { merged.loFilter.isIn = local.loFilter.isIn }
        if held(EqKey.loFreq) { merged.loFilter.freq = local.loFilter.freq }
        if held(EqKey.hiIn) { merged.hiFilter.isIn = local.hiFilter.isIn }
        if held(EqKey.hiFreq) { merged.hiFilter.freq = local.hiFilter.freq }

        // Only when it moved - an unchanged write still rebuilds every
        // view watching the model, the same reason channels is compared.
        if merged != eq { eq = merged }
    }
}

extension AppModel: MdnsDiscoveryDelegate {
    func mdnsDidFindServer(_ server: DiscoveredServer) {
        if let index = discoveredServers.firstIndex(where: { $0.id == server.id }) {
            discoveredServers[index] = server
        } else {
            discoveredServers.append(server)
        }
        if resumeToken != nil, isSavedServer(server) {
            resume(host: server.host, port: server.port)
        }
    }

    func mdnsDidLoseServer(id: String) {
        discoveredServers.removeAll { $0.id == id }
    }
}

/// Names each EQ value for the hold and the write throttle in AppModel.
private enum EqKey {
    static let eqIn = "eq_in"
    static let loIn = "lo_in"
    static let loFreq = "lo_freq"
    static let hiIn = "hi_in"
    static let hiFreq = "hi_freq"

    static func band(_ param: String, _ band: Int) -> String { "\(param):\(band)" }

    static func of(_ write: EqWrite) -> String {
        switch write {
        case .eqIn: return eqIn
        case .bandOn(let n, _): return band("on", n)
        case .freq(let n, _): return band("freq", n)
        case .gain(let n, _): return band("gain", n)
        case .q(let n, _): return band("q", n)
        case .filterIn(let lo, _): return lo ? loIn : hiIn
        case .filterFreq(let lo, _): return lo ? loFreq : hiFreq
        }
    }
}
