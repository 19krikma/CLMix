import SwiftUI

struct ConnectView: View {
    @EnvironmentObject var model: AppModel
    @Environment(\.scenePhase) private var scenePhase
    @Environment(\.openURL) private var openURL

    @StateObject private var localNetwork = LocalNetworkPermission()

    // The server last logged in to, written by submit() - AppModel reads
    // the same keys to resume a saved session and to recognise that server
    // in the list. The name is the one it announced; empty for an address
    // typed by hand.
    @AppStorage("clmix.host") private var host = ""
    @AppStorage("clmix.port") private var port = "8765"
    @AppStorage("clmix.serverName") private var serverName = ""
    @AppStorage("clmix.username") private var username = ""
    @State private var password = ""
    @State private var showPassword = false

    /// The server address field: "192.168.1.20" means the default port,
    /// "192.168.1.20:9000" names another. A picked row fills it too, while
    /// it stays folded away.
    @State private var address = ""

    // Both start closed/disabled - there's nothing to type credentials
    // for until a server has been picked: a row in the list (which a
    // returning user's own server is, for them, as soon as it turns up),
    // or an address typed in by hand.
    @State private var showManualFields = false
    @State private var credentialsEnabled = false

    /// The user opened "Enter address manually" themselves - so a server
    /// turning up in the list must not fold away what they are typing,
    /// the way it may when the fields were opened for them.
    @State private var manualOpenedByUser = false

    // Said under the field itself when the form can't be sent as it is.
    @State private var addressError: String?
    @State private var usernameError: String?
    @State private var passwordError: String?

    // A scan window: open on arrival and again on every tap of the
    // refresh control, closed thirty seconds later. It is what the
    // spinner reports and what decides whether Manual is ever offered -
    // discovery itself keeps browsing underneath either way, so a server
    // that announces itself late still turns up in the list.
    @State private var scanGeneration = 0
    // True from the first frame rather than waiting for the task below
    // to say so, which would show the refresh control for one frame on
    // a screen that is already scanning.
    @State private var scanning = true

    // The id of whichever discovered server was last tapped - only that
    // row fills with the accent color at a time, mirroring Android's
    // ConnectActivity (setRowSelected): every other row stays in its
    // plain, unselected appearance instead of every row being filled.
    @State private var selectedServerID: String?

    private enum Field { case address, username, password }
    @FocusState private var focusedField: Field?

    /// How long the spinner says it is looking before the empty list says
    /// it found nothing. Announcement on a quiet network is usually
    /// answered inside a second or two; discovery keeps browsing after
    /// this either way, so a late server still turns up. Manual entry no
    /// longer waits on it. Matches Android's SCAN_WINDOW_MS.
    private static let scanWindow: TimeInterval = 10

    /// How long a returning user's server gets to turn up in the list
    /// before it is taken to be one typed in by hand - see
    /// savedServerFallback.
    private static let savedServerWait: TimeInterval = 3

    private static let defaultPort = 8765

    var body: some View {
        GeometryReader { outerGeo in
            // An iPad is landscape at all times (AppDelegate), and there
            // the form moves to a panel down the right while the artwork
            // has the rest of the screen - see sideLayout. The upright
            // check is only a guard for the moment before the turn.
            if LargeScreen.isActive && outerGeo.size.width > outerGeo.size.height {
                sideLayout(size: outerGeo.size)
            } else {
                phoneLayout(size: outerGeo.size)
            }
        }
        // The artwork runs to the very top of the screen, under the
        // status bar/notch, same as Android's enableEdgeToEdge() - the
        // clock and status icons sit over the picture itself rather than
        // over an opaque bar. Only the top edge here: the form still
        // respects the home indicator's safe area at the bottom, same as
        // before, while the background reaches past it on its own.
        .ignoresSafeArea(edges: .top)
        .onAppear {
            address = Self.formatAddress(host: host, port: port)
            model.startDiscovery()
            model.resumeSessionIfPossible()
            // Discovery has already raised the system prompt by now, so
            // checking straight away asks the user nothing new.
            localNetwork.check()
            autoSelect()
        }
        .onChange(of: model.discoveredServers) { _, _ in autoSelect() }
        .task {
            try? await Task.sleep(for: .seconds(Self.savedServerWait))
            guard !Task.isCancelled else { return }
            savedServerFallback()
        }
        .onDisappear { model.stopDiscovery() }
        // Back from Settings, or from the system's own prompt (which
        // takes the app out of the active state while it is up): the
        // badge always shows the live answer, so read it again.
        .onChange(of: scenePhase) { _, phase in
            if phase == .active { localNetwork.check() }
        }
        // Keyed on the generation, so a refresh cancels the window in
        // flight and opens a fresh one rather than letting the first
        // one's deadline close the second. A cancelled run deliberately
        // leaves `scanning` alone: the run replacing it sets it true on
        // its own first line, and the only other way out of here is the
        // view going away.
        .task(id: scanGeneration) {
            scanning = true
            try? await Task.sleep(for: .seconds(Self.scanWindow))
            guard !Task.isCancelled else { return }
            withAnimation { scanning = false }
        }
    }

    /// The form itself, the same on every layout - only where it sits and
    /// what is behind it change.
    private var formContent: some View {
        VStack(alignment: .leading, spacing: 0) {
            discoveredBox
                .padding(.bottom, 18)

            // Sits immediately above the credentials it refers to,
            // rather than below the button - mirrors Android's
            // message_label moving there in ConnectActivity.
            if !model.statusMessage.isEmpty {
                Text(model.statusMessage)
                    .font(.system(size: 14))
                    .foregroundStyle(model.statusIsError ? Color.clmixMuteActive : Color.secondary)
                    .fixedSize(horizontal: false, vertical: true)
                    .padding(.bottom, 12)
            }

            // Why the fields below are greyed out, until there is a
            // server to sign in to.
            if !credentialsEnabled {
                Text("Choose a server above to sign in.")
                    .font(.system(size: 14))
                    .foregroundStyle(Color.clmixOnSurfaceVariant)
                    .padding(.bottom, 12)
            }

            credentialField(
                "Username", text: $username, isSecure: false, field: .username,
                error: usernameError
            )
            .padding(.bottom, 14)
            credentialField(
                "Password", text: $password, isSecure: true, field: .password,
                error: passwordError
            )
            .padding(.bottom, 24)

            loginButton

            // A way out of an attempt that is taking too long. Below the
            // button, so nothing above it moves when it comes and goes.
            if model.isConnecting {
                Button("Cancel") { model.cancelConnect() }
                    .font(.system(size: 15, weight: .medium))
                    .foregroundStyle(Color.clmixPrimary)
                    .frame(maxWidth: .infinity)
                    .frame(height: 44)
                    .padding(.top, 8)
            }
        }
        .animation(.easeInOut(duration: 0.2), value: credentialsEnabled)
        .animation(.easeInOut(duration: 0.2), value: model.isConnecting)
    }

    /// The form's heading: compact on a phone, where it shares the screen
    /// with the lights, larger in the iPad's panel.
    private func header(compact: Bool) -> some View {
        VStack(alignment: .leading, spacing: 6) {
            Text("Connect")
                .font(.system(size: compact ? 24 : 30, weight: .bold))
                .foregroundStyle(Color.clmixOnSurface)
            Text("Pick your CLMix computer and sign in.")
                .font(.system(size: compact ? 14 : 15))
                .foregroundStyle(Color.clmixOnSurfaceVariant)
        }
        .frame(maxWidth: .infinity, alignment: .leading)
        .padding(.bottom, compact ? 18 : 28)
    }

    private func phoneLayout(size: CGSize) -> some View {
        // The artwork fills the screen rather than heading it, so
        // what this reserves is not room for a picture above the
        // form but the strip of picture the form deliberately stays
        // off: the hanging lights across the top. The same number
        // goes to the background, which starts its frost just above
        // it - see LoginBackgroundView.
        let contentTopPadding = size.height * LoginBackgroundView.contentTopFraction

        return ScrollView {
            VStack(spacing: 0) {
                header(compact: true)
                formContent
            }
            .padding(.horizontal, 28)
            .padding(.top, contentTopPadding)
            // Room to scroll the form clear of Demo and the gear, which
            // float over the bottom corner.
            .padding(.bottom, 28 + 72)
            .frame(maxWidth: .infinity)
        }
        // Behind the ScrollView rather than behind its content, so
        // the frosted band stays put while the form scrolls through
        // it - it marks where the controls are on screen, not where
        // they are in the scrolling content.
        .background {
            LoginBackgroundView(bandTop: contentTopPadding)
                .ignoresSafeArea()
        }
        // Over the form rather than in it, so it keeps its corner
        // whatever the form is doing above it.
        .overlay(alignment: .bottomTrailing) {
            cornerControls
                .padding(20)
        }
    }

    /// Width of the iPad's form panel: about a third of the screen, held
    /// between a large phone's width and a little more, so the fields
    /// never stretch into bars and the artwork keeps the larger share.
    static func sidePanelWidth(for size: CGSize) -> CGFloat {
        min(max(size.width * 0.34, 400), 480)
    }

    /// An iPad on its side: the artwork - lights and logo - across the
    /// left of the screen, the form in a frosted panel down the right,
    /// centred top to bottom. Putting the form over the middle of the
    /// picture the way the phone does would leave it a narrow strip in a
    /// wide screen with the logo hidden behind it.
    private func sideLayout(size: CGSize) -> some View {
        let panelWidth = Self.sidePanelWidth(for: size)

        return HStack(spacing: 0) {
            Spacer(minLength: 0)

            ScrollView {
                VStack(alignment: .leading, spacing: 0) {
                    header(compact: false)
                    formContent
                }
                .padding(.horizontal, 40)
                .padding(.vertical, 48)
                .frame(maxWidth: .infinity, minHeight: size.height)
            }
            .scrollBounceBehavior(.basedOnSize)
            .frame(width: panelWidth)
            .background {
                LoginSidePanelBackground()
                    .ignoresSafeArea()
            }
        }
        .background {
            LoginWideBackgroundView(panelWidth: panelWidth)
                .ignoresSafeArea()
        }
        .overlay(alignment: .bottomTrailing) {
            cornerControls
                .padding(24)
        }
    }

    // Always on screen, like Android's discovered_container - the list
    // under the heading grows and shrinks as servers come and go, a line
    // says what it is doing while it is empty, and "Enter address
    // manually" sits under a rule at the bottom as the fallback.
    private var discoveredBox: some View {
        VStack(spacing: 12) {
            Text("Servers on this network")
                .frame(maxWidth: .infinity)
                .frame(height: 52)
                // Over the title rather than beside it: the title stays
                // centred in the box whether or not anything is showing
                // here, so the header does not shift when a scan ends.
                .overlay(alignment: .trailing) { scanIndicator }

            if localNetwork.status == .denied {
                localNetworkBanner
            }

            if model.discoveredServers.isEmpty {
                Text(emptyListMessage)
                    .font(.system(size: 14))
                    .foregroundStyle(Color.clmixOnSurfaceVariant)
                    .multilineTextAlignment(.center)
                    .fixedSize(horizontal: false, vertical: true)
                    .frame(maxWidth: .infinity)
                    .padding(.horizontal, 8)
            } else {
                VStack(spacing: 8) {
                    ForEach(model.discoveredServers) { server in
                        serverRow(server)
                    }
                }
            }

            // Out to the box's own edges, against the 12pt padding
            // below: a rule that stopped short of them would read as
            // another control rather than as the box dividing.
            Rectangle()
                .fill(Color.clmixLoginOutline)
                .frame(height: 1)
                .padding(.horizontal, -12)

            manualSection
        }
        .padding(12)
        .overlay(boxBorder)
        .animation(.easeInOut(duration: 0.2), value: model.discoveredServers)
        .animation(.easeInOut(duration: 0.2), value: localNetwork.status)
    }

    /// The line in the empty list: still looking, or looked and found
    /// nothing - with the two things worth checking.
    private var emptyListMessage: String {
        scanning
            ? "Looking for CLMix on this Wi-Fi…"
            : "No servers found. Make sure CLMix is open on the computer and that this phone is on the same Wi-Fi."
    }

    /// The commonest reason the list stays empty on an iPhone, said where
    /// the list is: local network access was refused, and iOS will not ask
    /// again - so this goes straight to the switch in Settings.
    private var localNetworkBanner: some View {
        HStack(alignment: .center, spacing: 10) {
            Image(systemName: "exclamationmark.triangle.fill")
                .foregroundStyle(Color.clmixMuteActive)
            Text("Local network access is off, so CLMix can't find servers.")
                .font(.system(size: 14))
                .foregroundStyle(Color.clmixOnSurface)
                .fixedSize(horizontal: false, vertical: true)
            Spacer(minLength: 0)
            Button("Allow") {
                if let url = URL(string: UIApplication.openSettingsURLString) {
                    openURL(url)
                }
            }
            .font(.system(size: 14, weight: .semibold))
            .foregroundStyle(Color.clmixPrimary)
        }
        .padding(12)
        .background(
            RoundedRectangle(cornerRadius: 8).fill(Color.clmixMuteActive.opacity(0.12))
        )
        .overlay(
            RoundedRectangle(cornerRadius: 8).stroke(Color.clmixMuteActive.opacity(0.5), lineWidth: 1)
        )
    }

    /// The refresh control and the scan spinner share one slot, because
    /// they are the same thing in its two states: while a window is open
    /// the phone is already doing what the button asks for, and a button
    /// that restarts a scan already running is a button that looks
    /// broken. Tapping is what reopens the window, so the spinner
    /// returning is the tap's own feedback.
    @ViewBuilder
    private var scanIndicator: some View {
        if scanning {
            ProgressView()
                .controlSize(.small)
                .tint(Color.clmixPrimary)
                .frame(width: 44, height: 44)
                .accessibilityLabel("Looking for servers")
        } else {
            Button(action: rescan) {
                Image(systemName: "arrow.clockwise")
                    .font(.system(size: 17, weight: .semibold))
                    .frame(width: 44, height: 44)
            }
            .foregroundStyle(Color.clmixPrimary)
            .accessibilityLabel("Search again")
        }
    }

    /// Throws the list away and browses again from nothing, rather than
    /// leaving what is already there and waiting for more: a stale row
    /// for a desktop that has since gone is the one thing a refresh is
    /// for. The selection goes with it - the row it pointed at is gone -
    /// but the address it filled in stays, so a login already set up is
    /// not undone by asking the network again.
    private func rescan() {
        selectedServerID = nil
        model.restartDiscovery()
        scanGeneration += 1
    }

    /// Picked for the user when there is no real choice to make: the
    /// server they last logged in to, or - for someone who never has -
    /// the only one there is. Never over a row they picked or an address
    /// they are typing. For a returning user the cursor goes to the
    /// password, so signing in is just that and Go; not while their saved
    /// session is already resuming on it. Mirrors Android's onServerFound.
    private func autoSelect() {
        guard selectedServerID == nil, !manualOpenedByUser else { return }
        let servers = model.discoveredServers
        if let saved = servers.first(where: model.isSavedServer) {
            select(saved, focus: model.isConnecting ? nil : credentialsFocus)
        } else if host.isEmpty, servers.count == 1 {
            select(servers[0], focus: nil)
        }
    }

    /// Whichever credential is still empty, password first for a
    /// remembered username.
    private var credentialsFocus: Field {
        username.isEmpty ? .username : .password
    }

    /// The saved server has not turned up in the list a few seconds in -
    /// it was most likely typed in by hand, on a network that does not
    /// announce it. So the address field opens with it already filled in
    /// and the credentials unlock, rather than leaving a returning user to
    /// find "Enter address manually" again. (AppModel tries a saved
    /// session against it on the same clock.)
    private func savedServerFallback() {
        guard !host.isEmpty, selectedServerID == nil, !showManualFields else { return }
        withAnimation { showManualFields = true }
        credentialsEnabled = true
    }

    /// Makes `server` the one to sign in to: fills the (hidden) address
    /// field from it, folds the manual fields away and unlocks the
    /// credentials.
    private func select(_ server: DiscoveredServer, focus: Field?) {
        withAnimation { showManualFields = false }
        manualOpenedByUser = false
        addressError = nil
        address = Self.formatAddress(host: server.host, port: String(server.port))
        credentialsEnabled = true
        selectedServerID = server.id
        if let focus { focusedField = focus }
    }

    private func serverRow(_ server: DiscoveredServer) -> some View {
        let selected = selectedServerID == server.id
        let lastUsed = model.isSavedServer(server)

        return Button {
            select(server, focus: .username)
        } label: {
            // The name the server announces, and under it, smaller, where
            // it is - tagged when it is the one last used.
            VStack(spacing: 2) {
                Text(server.id)
                    .font(.system(size: 16))
                Text(rowDetail(server, lastUsed: lastUsed))
                    .font(.system(size: 12.5))
                    .opacity(0.8)
            }
            .frame(maxWidth: .infinity)
            .frame(minHeight: 56)
        }
        // Selected rows fill with the accent color, so their label needs
        // on_primary, a dark navy, rather than plain white.
        .foregroundStyle(selected ? Color.clmixOnPrimary : Color.primary)
        .background(selected ? Color.clmixPrimary : Color.clear)
        .overlay(
            RoundedRectangle(cornerRadius: 8)
                .stroke(selected ? Color.clear : Color.clmixLoginOutline, lineWidth: 1)
        )
        .clipShape(RoundedRectangle(cornerRadius: 8))
    }

    private func rowDetail(_ server: DiscoveredServer, lastUsed: Bool) -> String {
        let place = "\(server.host):\(server.port)"
        return lastUsed ? place + "  ·  Last used" : place
    }

    // A toggle - tapping again folds the field back and, with no row
    // picked, locks the credentials again. Always there, as a quiet link,
    // so nobody on a network that blocks announcement has to wait for a
    // scan to give up before they can get in.
    private var manualSection: some View {
        VStack(spacing: 8) {
            Button {
                let expanding = !showManualFields
                manualOpenedByUser = expanding
                if expanding {
                    // Typing an address is instead of a row, not as
                    // well as one.
                    selectedServerID = nil
                }
                withAnimation { showManualFields = expanding }
                credentialsEnabled = expanding
                if expanding { focusedField = .address } else { addressError = nil }
            } label: {
                Text("Enter address manually")
                    .font(.system(size: 14, weight: .medium))
                    .frame(maxWidth: .infinity)
                    .frame(height: 44)
            }
            .foregroundStyle(Color.clmixPrimary)

            if showManualFields {
                VStack(alignment: .leading, spacing: 6) {
                    TextField(
                        "Server address", text: $address,
                        prompt: Text("Server address, e.g. 192.168.1.20")
                    )
                    .keyboardType(.URL)
                    .textContentType(.URL)
                    .textInputAutocapitalization(.never)
                    .autocorrectionDisabled()
                    .focused($focusedField, equals: .address)
                    .submitLabel(.next)
                    .onSubmit { focusedField = credentialsFocus }
                    .fieldBox(borderColor: addressError == nil ? .clmixLoginOutline : .clmixMuteActive)
                    .onChange(of: address) { _, _ in addressError = nil }

                    fieldError(addressError)
                }
            }
        }
    }

    @ViewBuilder
    private func fieldError(_ message: String?) -> some View {
        if let message {
            Text(message)
                .font(.system(size: 12.5))
                .foregroundStyle(Color.clmixMuteActive)
                .padding(.leading, 4)
        }
    }

    /// Demo and the gear, floating in the bottom corner. Demo is a small
    /// pill rather than a box in the form, so it stays findable without
    /// competing with the real way in - the same place Android has it.
    private var cornerControls: some View {
        HStack(spacing: 10) {
            demoButton
            permissionsButton
        }
    }

    // Deliberately needs no server, no credentials and no network: App
    // Review has no desktop app or console to connect to, and a demo they
    // cannot reach is what got the first submission rejected under
    // Guideline 2.1.
    //
    // REMOVE WITH DEMO MODE.
    private var demoButton: some View {
        Button {
            model.enterDemoMode()
        } label: {
            Text("Demo")
                .font(.system(size: 14, weight: .bold))
                .padding(.horizontal, 16)
                .frame(height: 36)
                .background(Capsule().fill(.ultraThinMaterial))
                .overlay(Capsule().stroke(Color.clmixLoginOutline, lineWidth: 1))
                .contentShape(Capsule())
        }
        .foregroundStyle(Color.clmixPrimary)
        .disabled(model.isConnecting)
        .accessibilityLabel("Demo mode: explore CLMix without a mixer server")
    }

    /// A gear in the bottom corner that
    /// checks what CLMix needs from the phone and asks for whatever is
    /// missing - mirrors Android's permissions_button. On iOS that is
    /// local network access alone. Checking is what raises the system's
    /// prompt the first time; once refused, iOS never shows it again, so
    /// a tap on a refused button goes to this app's page in Settings,
    /// where the Local Network switch lives. The answer is the badge on
    /// its corner, always showing: a green tick, or a red mark whenever
    /// access is refused or could not be confirmed.
    private var permissionsButton: some View {
        let status = localNetwork.status

        return Button {
            if status == .denied,
               let url = URL(string: UIApplication.openSettingsURLString) {
                openURL(url)
            } else {
                localNetwork.check()
            }
        } label: {
            Image(systemName: "gearshape.fill")
                .font(.system(size: 18, weight: .medium))
                .frame(width: 48, height: 48)
                .background(Circle().fill(.ultraThinMaterial))
                .overlay(Circle().stroke(Color.clmixLoginOutline, lineWidth: 1))
                .contentShape(Circle())
        }
        .foregroundStyle(Color.clmixPrimary)
        .overlay(alignment: .topTrailing) { permissionsIcon(status) }
        .animation(.easeInOut(duration: 0.2), value: status)
        .accessibilityLabel(permissionsLabel(status))
    }

    private func permissionsLabel(_ status: LocalNetworkPermission.Status) -> String {
        switch status {
        case .unchecked: return "Check permissions"
        case .checking: return "Checking permissions"
        case .granted: return "Permissions: everything CLMix needs is allowed"
        case .denied: return "Permissions: tap to allow local network access in Settings"
        case .inconclusive: return "Permissions: couldn't tell, tap to try again"
        }
    }

    /// The permissions button's corner badge, on a disc of the window
    /// colour so the glyph's cut-out reads against the wallpaper.
    @ViewBuilder
    private func permissionsIcon(_ status: LocalNetworkPermission.Status) -> some View {
        switch status {
        case .checking:
            ProgressView()
                .controlSize(.mini)
                .tint(Color.clmixPrimary)
                .frame(width: 18, height: 18)
                .background(Circle().fill(Color.clmixBackground))
        case .granted:
            badge("checkmark.circle.fill", Color.clmixSecondary)
        case .denied, .inconclusive:
            badge("exclamationmark.circle.fill", Color.clmixMuteActive)
        case .unchecked:
            EmptyView()
        }
    }

    private func badge(_ symbol: String, _ color: Color) -> some View {
        Image(systemName: symbol)
            .font(.system(size: 18))
            .foregroundStyle(color)
            .background(Circle().fill(Color.clmixBackground))
            .accessibilityHidden(true)
    }

    // Rejected credentials tint both fields together, the one thing
    // typing into either of them clears - mirrors Android's
    // ConnectActivity marking username_layout/password_layout in red and
    // clearing on the first keystroke that follows.
    //
    // Tagged as username/password, so Password AutoFill can offer what
    // the Keychain has for them.
    @ViewBuilder
    private func credentialField(
        _ title: String, text: Binding<String>, isSecure: Bool, field: Field, error: String?
    ) -> some View {
        let border = (model.credentialsRejected || error != nil)
            ? Color.clmixMuteActive : Color.clmixLoginOutline

        VStack(alignment: .leading, spacing: 6) {
            // The focus binding has to sit on the field itself rather than
            // on anything wrapping it.
            Group {
                if isSecure {
                    HStack(spacing: 8) {
                        Group {
                            if showPassword {
                                TextField(title, text: text)
                                    .textInputAutocapitalization(.never)
                                    .autocorrectionDisabled()
                            } else {
                                SecureField(title, text: text)
                            }
                        }
                        .textContentType(.password)
                        .focused($focusedField, equals: field)
                        // Enter on the password field logs in; on username
                        // it moves to password. Both routed through the
                        // same path as the button - see submit().
                        .submitLabel(.go)
                        .onSubmit(submit)

                        Button {
                            showPassword.toggle()
                        } label: {
                            Image(systemName: showPassword ? "eye.slash" : "eye")
                                .font(.system(size: 16))
                                .frame(width: 36, height: 36)
                        }
                        .foregroundStyle(Color.clmixOnSurfaceVariant)
                        .accessibilityLabel(showPassword ? "Hide password" : "Show password")
                    }
                } else {
                    TextField(title, text: text)
                        .textContentType(.username)
                        .textInputAutocapitalization(.never)
                        .autocorrectionDisabled()
                        .focused($focusedField, equals: field)
                        .submitLabel(.next)
                        .onSubmit { focusedField = .password }
                }
            }
            .fieldBox(borderColor: border)
            .disabled(!credentialsEnabled)
            .opacity(credentialsEnabled ? 1 : 0.55)

            fieldError(error)
        }
        .onChange(of: text.wrappedValue) { _, _ in
            if field == .username { usernameError = nil } else { passwordError = nil }
            model.clearError()
        }
    }

    private var boxBorder: some View {
        RoundedRectangle(cornerRadius: 8).stroke(Color.clmixLoginOutline, lineWidth: 1)
    }

    // The spinner replaces the label while a login is in flight; a
    // failure ("Can't Reach Server", "No Snapshot Access") takes over the
    // label and tints the button red for a few seconds, then both revert
    // to plain "Log In" - mirrors Android's connect_button/connect_label/
    // connect_progress trio.
    //
    // Everything a login attempt needs, in one place: the button and
    // Enter on the password field both go through it, so there is one
    // login path rather than two that could drift - in particular a
    // second attempt cannot be started while one is already in flight.
    // The button stays tappable with fields empty: what is missing is
    // then said under each field, which a greyed-out button never says.
    private func submit() {
        guard !model.isConnecting else { return }
        addressError = nil
        usernameError = nil
        passwordError = nil

        guard credentialsEnabled else {
            model.showFormError("Choose a server above, or enter its address manually.")
            return
        }

        let parsed = Self.parseAddress(address)
        var firstBad: Field?
        if parsed.host.isEmpty || parsed.port == nil {
            withAnimation { showManualFields = true }
            addressError = parsed.host.isEmpty
                ? "Enter the server's address"
                : "The port after \":\" must be a number"
            firstBad = .address
        }
        let user = username.trimmingCharacters(in: .whitespaces)
        if user.isEmpty {
            usernameError = "Enter your username"
            firstBad = firstBad ?? .username
        }
        if password.isEmpty {
            passwordError = "Enter your password"
            firstBad = firstBad ?? .password
        }
        guard firstBad == nil, let portNumber = parsed.port else {
            focusedField = firstBad
            return
        }

        // The name is what finds this server again if its address
        // changes; a typed-in address has none.
        host = parsed.host
        port = String(portNumber)
        serverName = model.discoveredServers.first { $0.id == selectedServerID }?.id ?? ""
        username = user

        focusedField = nil
        model.connect(host: parsed.host, port: portNumber, username: user, password: password)
    }

    private var loginButton: some View {
        Button(action: submit) {
            Group {
                if model.isConnecting {
                    ProgressView()
                        .tint(Color.clmixOnPrimary)
                } else {
                    Text(model.buttonResultLabel ?? "Log In")
                        .fontWeight(.semibold)
                }
            }
            .frame(maxWidth: .infinity)
            .frame(height: 52)
        }
        .foregroundStyle(Color.clmixOnPrimary)
        .background(model.buttonResultIsRejection ? Color.clmixMuteActive : Color.clmixPrimary)
        .clipShape(RoundedRectangle(cornerRadius: 12))
        .animation(.easeInOut(duration: 0.25), value: model.buttonResultIsRejection)
        .disabled(model.isConnecting)
    }

    /// "host", or "host:port" when the port is not the default one.
    static func formatAddress(host: String, port: String) -> String {
        guard !host.isEmpty, !port.isEmpty, port != String(defaultPort) else { return host }
        return "\(host):\(port)"
    }

    /// The server address field, read back: a bare host means the default
    /// port, "host:port" names another; a scheme pasted in front is let go
    /// of. A nil port means the part after the colon is not a number.
    static func parseAddress(_ raw: String) -> (host: String, port: Int?) {
        var text = raw.trimmingCharacters(in: .whitespaces)
        for prefix in ["ws://", "http://"] where text.hasPrefix(prefix) {
            text.removeFirst(prefix.count)
        }
        if text.hasSuffix("/") { text.removeLast() }
        let colons = text.filter { $0 == ":" }.count
        // Exactly one colon: an IPv6 address has several, and is taken
        // whole on the default port.
        guard colons == 1, let colon = text.lastIndex(of: ":") else {
            return (text, defaultPort)
        }
        let hostPart = text[..<colon].trimmingCharacters(in: .whitespaces)
        let portPart = text[text.index(after: colon)...].trimmingCharacters(in: .whitespaces)
        return (hostPart, Int(portPart))
    }
}

private extension View {
    /// The connect screen's outlined text-field box - shared by the
    /// host/port fields and the credential ones, which build their own
    /// TextField/SecureField so a @FocusState binding can sit on it.
    func fieldBox(borderColor: Color) -> some View {
        self
            .padding(.horizontal, 14)
            .frame(height: 52)
            .overlay(RoundedRectangle(cornerRadius: 8).stroke(borderColor, lineWidth: 1))
    }
}
