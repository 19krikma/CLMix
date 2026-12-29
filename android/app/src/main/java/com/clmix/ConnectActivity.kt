package com.clmix

import android.Manifest
import android.animation.ArgbEvaluator
import android.animation.ValueAnimator
import android.content.Intent
import android.content.SharedPreferences
import android.content.pm.PackageManager
import android.content.res.ColorStateList
import android.net.Uri
import android.provider.Settings
import android.text.Editable
import android.text.TextWatcher
import android.graphics.Color
import android.graphics.Rect
import android.os.Build
import android.os.Handler
import android.os.Looper
import android.os.Bundle
import android.view.KeyEvent
import android.view.inputmethod.EditorInfo
import android.transition.AutoTransition
import android.transition.TransitionManager
import android.text.SpannableStringBuilder
import android.text.Spanned
import android.text.style.RelativeSizeSpan
import android.view.Gravity
import android.view.HapticFeedbackConstants
import android.view.View
import android.widget.FrameLayout
import android.widget.LinearLayout
import android.widget.TextView
import androidx.activity.enableEdgeToEdge
import androidx.activity.result.contract.ActivityResultContracts
import androidx.appcompat.app.AppCompatActivity
import androidx.core.animation.doOnEnd
import androidx.core.content.ContextCompat
import androidx.core.view.ViewCompat
import androidx.core.view.WindowCompat
import androidx.core.view.WindowInsetsCompat
import androidx.core.view.doOnNextLayout
import com.clmix.databinding.ActivityConnectBinding
import com.google.android.material.button.MaterialButton
import kotlin.math.max
import kotlin.math.min

class ConnectActivity : AppCompatActivity(), MixerClientListener, MdnsDiscoveryListener {
    private lateinit var binding: ActivityConnectBinding
    private lateinit var prefs: SharedPreferences
    private lateinit var mdnsDiscovery: MdnsDiscovery

    // Keyed by mDNS service name so a re-announcement updates the existing
    // row in place instead of piling up duplicates.
    private val discoveredRows = mutableMapOf<String, MaterialButton>()

    // The row for whichever discovered server was last tapped - only this
    // one is filled blue at a time, everything else stays outlined.
    private var selectedRow: MaterialButton? = null

    // Stashed from the form (or a saved session) at connect time so
    // onConnected() knows how to log in once the socket is open, without
    // persisting the password itself to disk. Exactly one of
    // pendingPassword/pendingToken is used per attempt.
    private var pendingUsername: String = ""
    private var pendingPassword: String = ""
    private var pendingToken: String? = null

    // A saved session waiting for its server to turn up in discovery.
    // Resuming is held back until then, so a launch with the desktop
    // off (or on another network) doesn't try an address that isn't
    // there and greet the user with "Can't Reach Server".
    private var resumeToken: String? = null

    // The server this phone last logged in to, as saved by attemptConnect:
    // what a discovered row is matched against to pick it for a returning
    // user, tag it "Last used", and resume a saved session on. The name is
    // the one it announced, which survives the computer being given a new
    // IP address; empty for an address typed by hand.
    private var savedHost: String = ""
    private var savedPort: String = DEFAULT_PORT
    private var savedName: String = ""

    // Where the attempt in flight is going, for the message that says it
    // could not get there.
    private var pendingAddress: String = ""

    // The user opened "Enter address manually" themselves - so a server
    // turning up in the list must not fold away what they are typing, the
    // way it may when the fields were opened for them (see
    // savedServerFallback).
    private var manualOpenedByUser = false
    private var credentialsEnabled = false

    // True while the two credential fields are shown as rejected - the
    // one thing typing into them clears.
    private var credentialsRejected = false

    // Whether what's on the message line is a failure rather than
    // progress. Both onLoginResult and onError report a failure and then
    // close the socket, and that close comes back through onDisconnected
    // a moment later - which must not wipe the message explaining what
    // just went wrong.
    private var showingError = false

    // The button's normal look, captured before anything recolors it.
    private var buttonBackground: ColorStateList? = null

    // Runs the blue <-> red tint change. Held so a second result landing
    // mid-fade cancels the first rather than fighting it.
    private var colorAnimator: ValueAnimator? = null

    // A failure shown on the button itself holds for RESULT_HOLD_MS and
    // then puts the button back. Tracked so the callbacks that fire in
    // the meantime - notably onDisconnected, which arrives right after
    // the socket the failure closed - don't reset it early.
    private val resultHandler = Handler(Looper.getMainLooper())
    private var showingButtonResult = false

    // A scan window: open on arrival and again on every tap of the
    // refresh control, closed SCAN_WINDOW_MS later. It is what the
    // spinner reports and what decides whether Manual is ever offered -
    // discovery itself keeps browsing underneath either way, so a server
    // that announces itself late still turns up in the list.
    private val scanHandler = Handler(Looper.getMainLooper())

    private var scanning = false

    /**
     * The saved server has not turned up in the list a few seconds in - it
     * was most likely typed in by hand, on a network that does not announce
     * it. So the address fields open with it already filled in and the
     * credentials unlock, rather than leaving a returning user to find
     * "Enter address manually" again; and a saved session is tried against
     * it directly, which a hand-typed server would otherwise never get,
     * since resuming waits for the list. A failure of that try is quiet -
     * the form is already there.
     */
    private val savedServerFallback = Runnable {
        if (selectedRow != null || loading || MixerClient.isConnected) return@Runnable
        setManualFieldsExpanded(true)
        setCredentialsEnabled(true)

        val token = resumeToken ?: return@Runnable
        val port = savedPort.toIntOrNull() ?: return@Runnable
        resumeToken = null
        startAttempt(savedHost, port, token = token)
    }

    // Guards the button while a login is in flight. The button stays
    // enabled (a disabled MaterialButton greys out, which looks wrong
    // under a spinner) so clicks are ignored here instead.
    private var loading = false

    // Asks for whatever runtimePermissions() reports missing - at launch for
    // notifications alone, and from the permissions button for the lot. The
    // badge is brought up to date with whatever the dialog decided.
    private val permissionsLauncher =
        registerForActivityResult(ActivityResultContracts.RequestMultiplePermissions()) {
            updatePermissionsBadge()
        }

    // Top system-bar inset, cached from the last insets pass so the banner
    // offset can be recomputed on a width change without waiting for another.
    private var statusBarInset = 0

    // How far down the form starts: a fixed share of the screen, which is the
    // strip of wallpaper the form deliberately stays off - the hanging lights
    // across the top. Off the screen's height rather than the artwork's own
    // proportions, because the picture now fills the window instead of
    // heading it, and the same number goes to the background, which starts
    // its frost just above the form (see LoginBackgroundView).
    //
    // Not added to the status bar inset but maxed against it: the wallpaper
    // is drawn from y=0, status bar included, so adding the two would leave a
    // bar-sized hole above the form on a phone with a tall cutout.
    private fun contentTopFor(screenHeight: Int): Int {
        val height = if (screenHeight > 0) {
            screenHeight
        } else {
            resources.displayMetrics.heightPixels
        }
        return max(
            statusBarInset,
            (height * LoginBackgroundView.CONTENT_TOP_FRACTION).toInt()
        )
    }

    /**
     * Where the form goes. A phone has it over the artwork, under the strip
     * of lights (LoginBackgroundView). A tablet gives it a frosted panel of
     * its own beside the artwork (LoginWideBackgroundView), as the iPad
     * does: down the right on its side, which is how tablets are held (see
     * TabletLandscape), or along the bottom should one end up upright.
     */
    private enum class LoginLayout { PHONE, SIDE, BOTTOM }

    private var layoutMode = LoginLayout.PHONE
    private var panelSizePx = 0

    // The content's own padding from the layout, and the system bars as of
    // the last insets pass - what every layout's padding is built from.
    private val contentBasePadding = Rect()
    private val lastBars = Rect()

    private fun layoutModeFor(width: Int, height: Int): LoginLayout = when {
        !isLargeScreen() -> LoginLayout.PHONE
        width >= height -> LoginLayout.SIDE
        else -> LoginLayout.BOTTOM
    }

    /** The form's padding in the current layout: under the lights on a
     *  phone, or set in from the panel's edges on a tablet - where an
     *  upright tablet's bottom panel also holds the form to a column
     *  rather than stretching the fields across the whole screen. */
    private fun expectedContentPadding(): Rect = when (layoutMode) {
        LoginLayout.PHONE -> Rect(
            contentBasePadding.left + lastBars.left,
            contentBasePadding.top + contentTopFor(binding.loginBackground.height),
            contentBasePadding.right + lastBars.right,
            // Room to scroll the form clear of Demo and the gear, which
            // float over the bottom corner.
            contentBasePadding.bottom + lastBars.bottom + dpToPx(CORNER_CLEARANCE_DP)
        )
        LoginLayout.SIDE -> Rect(
            dpToPx(PANEL_PADDING_H_DP),
            dpToPx(PANEL_PADDING_V_DP) + lastBars.top,
            dpToPx(PANEL_PADDING_H_DP) + lastBars.right,
            dpToPx(PANEL_PADDING_V_DP) + lastBars.bottom
        )
        LoginLayout.BOTTOM -> {
            val side = max(
                dpToPx(PANEL_PADDING_H_DP),
                (binding.root.width - dpToPx(PANEL_FORM_MAX_WIDTH_DP)) / 2
            )
            Rect(
                side + lastBars.left,
                dpToPx(PANEL_PADDING_H_DP),
                side + lastBars.right,
                dpToPx(PANEL_PADDING_H_DP) + lastBars.bottom
            )
        }
    }

    /** Puts the form where [layoutModeFor] says for a window of [width] x
     *  [height]. A no-op when nothing would change, so it is safe to call
     *  on every layout. */
    private fun applyLayoutMode(width: Int, height: Int) {
        val mode = layoutModeFor(width, height)
        val panel = when (mode) {
            LoginLayout.PHONE -> 0
            // About a third of the width, held between a large phone's
            // width and a little more - the iPad's numbers.
            LoginLayout.SIDE ->
                (width * 0.34f).toInt().coerceIn(dpToPx(400), dpToPx(480))
            // Enough for the whole form on most screens, leaving the
            // artwork at least the top of the screen.
            LoginLayout.BOTTOM -> {
                val low = min(dpToPx(560), height)
                (height * 0.56f).toInt().coerceIn(low, max(low, height - dpToPx(200)))
            }
        }
        if (mode == layoutMode && panel == panelSizePx) return
        layoutMode = mode
        panelSizePx = panel

        val phone = mode == LoginLayout.PHONE
        binding.loginBackground.visibility = if (phone) View.VISIBLE else View.GONE
        binding.loginWideBackground.visibility = if (phone) View.GONE else View.VISIBLE
        binding.loginWideBackground.setPanel(panel, mode == LoginLayout.BOTTOM)
        // Compact on a phone, where it shares the screen with the lights.
        binding.panelTitle.textSize = if (phone) 24f else 30f
        binding.panelSubtitle.textSize = if (phone) 14f else 15f
        (binding.panelHeader.layoutParams as LinearLayout.LayoutParams).bottomMargin =
            dpToPx(if (phone) 18 else 28)

        val lp = binding.formScroll.layoutParams as FrameLayout.LayoutParams
        when (mode) {
            LoginLayout.PHONE -> {
                lp.width = FrameLayout.LayoutParams.MATCH_PARENT
                lp.height = FrameLayout.LayoutParams.MATCH_PARENT
                lp.gravity = Gravity.TOP or Gravity.START
            }
            LoginLayout.SIDE -> {
                lp.width = panel
                lp.height = FrameLayout.LayoutParams.MATCH_PARENT
                lp.gravity = Gravity.END
            }
            LoginLayout.BOTTOM -> {
                lp.width = FrameLayout.LayoutParams.MATCH_PARENT
                lp.height = panel
                lp.gravity = Gravity.BOTTOM
            }
        }
        binding.formScroll.layoutParams = lp
        binding.formScroll.background = if (phone) null else LoginPanelDrawable(
            ContextCompat.getColor(this, R.color.login_outline),
            edgeAtTop = mode == LoginLayout.BOTTOM,
            hairlinePx = max(1f, resources.displayMetrics.density)
        )
        // Centred top to bottom in the panel, as on the iPad. Never on a
        // phone, where it would fight the fixed top - see the layout.
        binding.content.gravity = if (phone) Gravity.NO_GRAVITY else Gravity.CENTER_VERTICAL

        val padding = expectedContentPadding()
        binding.content.setPadding(padding.left, padding.top, padding.right, padding.bottom)
        binding.content.requestLayout()
    }

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        enableEdgeToEdge()
        binding = ActivityConnectBinding.inflate(layoutInflater)
        setContentView(binding.root)

        // The wallpaper runs to the very top of the window, under the status
        // bar, so what the clock and icons sit on is the artwork rather than
        // the window background - which is dark, so they stay white.
        WindowCompat.getInsetsController(window, window.decorView)
            .isAppearanceLightStatusBars = false

        // Android 15+ (targetSdk 35+) draws this activity edge-to-edge by
        // default now - pad the scrolling content by the system bar insets
        // (on top of its own 28dp padding) so the form isn't under the
        // status bar and the button isn't under the nav bar/gesture strip.
        // The top inset is folded into the banner offset below rather than
        // applied here, because the banner is what actually sits under the
        // status bar.
        val scrollBasePaddingBottom = binding.formScroll.paddingBottom
        contentBasePadding.set(
            binding.content.paddingLeft, binding.content.paddingTop,
            binding.content.paddingRight, binding.content.paddingBottom
        )
        // Straight away, off the window's size, so a tablet doesn't open
        // on a frame of the phone layout; the root's listener below keeps
        // it right through rotations and resizes.
        resources.displayMetrics.let { applyLayoutMode(it.widthPixels, it.heightPixels) }
        binding.root.addOnLayoutChangeListener { view, left, top, right, bottom, _, _, _, _ ->
            val mode = layoutModeFor(right - left, bottom - top)
            if (mode != layoutMode || mode != LoginLayout.PHONE) {
                // Posted: a relayout asked for inside a layout pass is dropped.
                view.post { applyLayoutMode(view.width, view.height) }
            }
        }
        ViewCompat.setOnApplyWindowInsetsListener(binding.content) { view, insets ->
            val bars = insets.getInsets(WindowInsetsCompat.Type.systemBars())
            val ime = insets.getInsets(WindowInsetsCompat.Type.ime())
            statusBarInset = bars.top
            lastBars.set(bars.left, bars.top, bars.right, bars.bottom)

            val padding = expectedContentPadding()
            view.setPadding(padding.left, padding.top, padding.right, padding.bottom)

            // The floating controls are a child of the window-sized root,
            // so nothing else has moved them clear of the gesture strip.
            (binding.cornerControls.layoutParams as FrameLayout.LayoutParams).apply {
                val base = dpToPx(20)
                if (bottomMargin != base + bars.bottom || marginEnd != base + bars.right) {
                    bottomMargin = base + bars.bottom
                    marginEnd = base + bars.right
                    binding.cornerControls.requestLayout()
                }
            }

            // The keyboard's height goes on the ScrollView, not on the
            // content inside it. This screen draws edge-to-edge, so the
            // window does not resize when the IME opens - the ScrollView
            // still believes its viewport is the whole screen, decides
            // the password field is already visible, and scrolls
            // nowhere. Padding the scrolling container is what tells it
            // that its bottom 850px are behind the keyboard, which is
            // both what makes room and what makes requestRectangleOnScreen
            // below actually move.
            binding.formScroll.setPadding(
                binding.formScroll.paddingLeft,
                binding.formScroll.paddingTop,
                binding.formScroll.paddingRight,
                scrollBasePaddingBottom + ime.bottom
            )

            imeInsetBottom = ime.bottom
            val keyboardOpen = ime.bottom > 0

            if (keyboardOpen && !imeWasOpen) {
                // Padding alone only makes room; the field still has to be
                // brought into it - and only once the padding above has
                // actually been laid out. post() is too early: it runs
                // before the layout pass, so the ScrollView still measures
                // its old, shorter content and concludes there is nowhere
                // to scroll. doOnNextLayout runs after it, when the scroll
                // range reflects the keyboard.
                view.doOnNextLayout { scrollFocusedFieldIntoView() }
            }

            imeWasOpen = keyboardOpen
            insets
        }
        // The screen's height isn't known when the insets first arrive, and
        // it is stale whenever insets land ahead of a layout at a new size.
        // Locking and unlocking the phone can do this: the form came back
        // pushed down by exactly the landscape/portrait ratio, i.e. the
        // insets pass padded for a landscape-height screen and nothing ever
        // put it back. So every layout checks the offset against the size the
        // window was actually laid out at, rather than only reacting when it
        // changes: setPadding is a no-op when nothing differs, so this
        // settles after one extra pass at most.
        //
        // Posted, not applied here: this runs inside the layout pass, and a
        // relayout asked for from in there is dropped. The padding changed
        // but the boxes stayed where the old value put them, and as the form
        // clips to its padding, turning landscape -> portrait cut the top
        // ~200px off Discovered until something else happened to relayout.
        binding.content.addOnLayoutChangeListener { view, _, _, _, _, _, _, _, _ ->
            val expected = expectedContentPadding()
            // On a phone the heading is the first child with no margin, so
            // once laid out its top is the padding - if not, the padding
            // moved without a relayout and the boxes are sitting where the
            // old value was. (On a tablet the form is centred, so only the
            // padding is checked.)
            val stale = view.paddingTop != expected.top ||
                view.paddingLeft != expected.left ||
                view.paddingRight != expected.right ||
                view.paddingBottom != expected.bottom ||
                (layoutMode == LoginLayout.PHONE &&
                    binding.panelHeader.top != view.paddingTop)
            if (stale) {
                view.post {
                    val e = expectedContentPadding()
                    view.setPadding(e.left, e.top, e.right, e.bottom)
                    view.requestLayout()
                }
            }
            if (layoutMode != LoginLayout.PHONE) return@addOnLayoutChangeListener
            // The band is pinned to the form it sits behind rather than to any
            // fixed height. The heading's top is already in the background's
            // own coordinates: content and wallpaper share a parent, the
            // content sits at its top-left, and the band is deliberately
            // measured at rest - it marks where the controls are on screen,
            // and stays put when the form scrolls through it.
            binding.loginBackground.setBandTop(binding.panelHeader.top.toFloat())
        }

        prefs = getSharedPreferences("connection", MODE_PRIVATE)
        savedHost = prefs.getString("host", "") ?: ""
        savedPort = prefs.getString("port", DEFAULT_PORT) ?: DEFAULT_PORT
        savedName = prefs.getString("server_name", "") ?: ""
        binding.hostInput.setText(formatAddress(savedHost, savedPort))
        binding.usernameInput.setText(prefs.getString("username", ""))

        // Username/password stay disabled until there is a server to sign
        // in to - picked from the list (which a returning user's own server
        // is, for them, as soon as it turns up), or typed in by hand. The
        // hint above them says so.
        setCredentialsEnabled(false)

        binding.discoveredRefresh.setOnClickListener { rescan() }

        // REMOVE WITH DEMO MODE.
        binding.demoContainer.setOnClickListener { if (!loading) enterDemoMode() }

        binding.manualButton.setOnClickListener {
            val expanding = binding.manualFields.visibility != View.VISIBLE
            manualOpenedByUser = expanding
            if (expanding) {
                // Typing an address is instead of a row, not as well as one.
                selectedRow?.let { setRowSelected(it, selected = false) }
                selectedRow = null
                scanHandler.removeCallbacks(savedServerFallback)
            }
            setManualFieldsExpanded(expanding)
            setCredentialsEnabled(expanding)
            if (expanding) binding.hostInput.requestFocus()
        }

        binding.cancelButton.setOnClickListener { cancelAttempt() }

        buttonBackground = binding.connectButton.backgroundTintList
        setUpButtonLabel()

        binding.usernameInput.addTextChangedListener(clearErrorOnType(binding.usernameLayout))
        binding.passwordInput.addTextChangedListener(clearErrorOnType(binding.passwordLayout))
        binding.hostInput.addTextChangedListener(clearErrorOnType(binding.hostLayout))

        binding.connectButton.setOnClickListener {
            if (!loading) attemptConnect()
        }

        // Enter on the password field submits, the way it already moves
        // from username to password. Goes through the same guard and the
        // same call as the button so there is one login path, not two
        // that could drift - in particular a second attempt cannot be
        // started while one is already in flight.
        binding.passwordInput.setOnEditorActionListener { _, actionId, event ->
            val submitted = actionId == EditorInfo.IME_ACTION_DONE ||
                actionId == EditorInfo.IME_ACTION_GO ||
                // A hardware or Bluetooth keyboard sends the key itself
                // rather than an IME action id. ACTION_DOWN only, or the
                // matching ACTION_UP would submit a second time.
                (event?.keyCode == KeyEvent.KEYCODE_ENTER &&
                    event.action == KeyEvent.ACTION_DOWN)

            if (submitted && !loading) {
                attemptConnect()
            }

            submitted
        }

        mdnsDiscovery = MdnsDiscovery(this)

        requestNotificationPermission()

        binding.permissionsButton.setOnClickListener { onPermissionsTapped() }

        // Silently resume a previous session instead of making the user
        // log in again every time the app is relaunched after being fully
        // closed (see SessionStore) - only when we're not already
        // connected, so navigating back here from AuxListActivity/
        // MixerActivity doesn't tear down a perfectly good live socket.
        val token = SessionStore.getToken(this)
        // The connect itself waits for discovery to find that same server
        // (see onServerFound), or for savedServerFallback to give up on it.
        if (token != null && savedHost.isNotEmpty() && !MixerClient.isConnected) {
            resumeToken = token
        }
    }

    /** "host", or "host:port" when the port is not the default one. */
    private fun formatAddress(host: String, port: String): String =
        if (host.isEmpty() || port.isEmpty() || port == DEFAULT_PORT) host else "$host:$port"

    /** The server address field, read back as host and port: a bare host
     *  means the default port, "host:port" names another. A scheme someone
     *  pasted in front of it is let go of. Null port text means the part
     *  after the colon is not a number. */
    private fun parseAddress(raw: String): Pair<String, Int?> {
        val text = raw.trim()
            .removePrefix("ws://").removePrefix("http://").removeSuffix("/")
        val colon = text.lastIndexOf(':')
        // Exactly one colon: an IPv6 address has several, and is taken
        // whole on the default port.
        if (colon < 0 || text.indexOf(':') != colon) {
            return text to DEFAULT_PORT.toInt()
        }
        return text.substring(0, colon).trim() to text.substring(colon + 1).trim().toIntOrNull()
    }

    /** The saved server, recognised in the list by its address or by the
     *  name it announces. */
    private fun isSavedServer(server: DiscoveredServer): Boolean =
        (savedHost.isNotEmpty() && server.host == savedHost) ||
            (savedName.isNotEmpty() && server.name == savedName)

    /** Resumes the saved session against [server] if it is the one the
     *  session was issued by. One try only - whatever happens next, the
     *  form is what's left. */
    private fun maybeResume(server: DiscoveredServer) {
        val token = resumeToken ?: return
        if (!isSavedServer(server) || loading || MixerClient.isConnected) return

        resumeToken = null
        startAttempt(server.host, server.port, token = token)
    }

    // The button stays put (unlike the old design, which hid it once
    // tapped) - it's now a fold/unfold toggle, so it needs to stick
    // around to fold the fields back again.
    private fun setManualFieldsExpanded(expanded: Boolean) {
        if (!expanded) manualOpenedByUser = false
        if ((binding.manualFields.visibility == View.VISIBLE) == expanded) return
        TransitionManager.beginDelayedTransition(binding.content, AutoTransition())
        binding.manualFields.visibility = if (expanded) View.VISIBLE else View.GONE
        if (!expanded) binding.hostLayout.error = null
    }

    private fun setCredentialsEnabled(enabled: Boolean) {
        credentialsEnabled = enabled
        binding.usernameInput.isEnabled = enabled
        binding.passwordInput.isEnabled = enabled
        val hint = if (enabled) View.GONE else View.VISIBLE
        if (binding.credentialsHint.visibility != hint) {
            TransitionManager.beginDelayedTransition(binding.content, AutoTransition())
            binding.credentialsHint.visibility = hint
        }
    }

    // Progress ("Connecting...", "Logging in...") - ordinary text, and
    // never reddens the fields, since nothing is wrong with them.
    private fun showStatus(message: String) {
        showingError = false
        setMessage(message, ContextCompat.getColor(this, R.color.on_surface_variant))
        setCredentialsRejected(false)
    }

    // rejectedCredentials marks the two fields as the thing to fix. It's
    // false for failures the typed username/password had nothing to do
    // with - an unreachable server, a snapshot the account isn't allowed
    // on - which still show in red here but leave the fields alone.
    private fun showError(message: String, rejectedCredentials: Boolean = false) {
        showingError = true
        setMessage(message, ContextCompat.getColor(this, R.color.mute_active))
        setCredentialsRejected(rejectedCredentials)
    }

    private fun clearMessage() {
        showingError = false
        setMessage("", 0)
        setCredentialsRejected(false)
    }

    private fun setMessage(message: String, color: Int) {
        val visibility = if (message.isEmpty()) View.GONE else View.VISIBLE

        if (binding.messageLabel.visibility != visibility) {
            TransitionManager.beginDelayedTransition(binding.content, AutoTransition())
        }

        binding.messageLabel.text = message
        binding.messageLabel.visibility = visibility

        if (message.isNotEmpty()) {
            binding.messageLabel.setTextColor(color)
        }
    }

    private fun setCredentialsRejected(rejected: Boolean) {
        val strokeColor = ContextCompat.getColorStateList(
            this,
            if (rejected) R.color.text_input_stroke_error else R.color.text_input_stroke
        )

        binding.usernameLayout.setBoxStrokeColorStateList(strokeColor!!)
        binding.passwordLayout.setBoxStrokeColorStateList(strokeColor)

        credentialsRejected = rejected
    }

    // A field left empty, or an address that is not one: said under the
    // field itself rather than in a toast that is gone before it is read.
    private fun clearFieldErrors() {
        binding.hostLayout.error = null
        binding.usernameLayout.error = null
        binding.passwordLayout.error = null
    }

    // Typing into either field is the user acting on the rejection, so
    // the whole error state - red borders and the message above them -
    // clears on the first keystroke in either box rather than lingering
    // while they retype.
    // The button's label is a TextSwitcher rather than the button's own
    // text so it can slide: each change animates the outgoing label out
    // one edge while the incoming one arrives from the other.
    private fun setUpButtonLabel() {
        binding.connectLabel.setFactory {
            TextView(this).apply {
                // Full height, centered text: the switcher is the
                // button's height, and the slide animations move each
                // label by 100% of its own height - so filling it is
                // what makes a label travel exactly one button's worth
                // as it enters or leaves.
                layoutParams = FrameLayout.LayoutParams(
                    FrameLayout.LayoutParams.MATCH_PARENT,
                    FrameLayout.LayoutParams.MATCH_PARENT
                )
                gravity = Gravity.CENTER
                textSize = 16f
                setTextColor(ContextCompat.getColor(this@ConnectActivity, R.color.on_primary))
                typeface = android.graphics.Typeface.DEFAULT_BOLD
            }
        }

        binding.connectLabel.setCurrentText(LABEL_LOGIN)
        binding.connectButton.contentDescription = LABEL_LOGIN
    }

    // rising = the new label comes up from the bottom (a result arriving);
    // falling = it drops in from the top (going back to "Login").
    private fun setButtonLabel(label: String, rising: Boolean) {
        binding.connectLabel.setInAnimation(
            this, if (rising) R.anim.button_label_in_up else R.anim.button_label_in_down
        )
        binding.connectLabel.setOutAnimation(
            this, if (rising) R.anim.button_label_out_up else R.anim.button_label_out_down
        )

        binding.connectLabel.setText(label)
        binding.connectButton.contentDescription = label
    }

    // Cross-fades the fill instead of snapping between blue and red.
    private fun animateButtonColor(toColor: Int, restore: ColorStateList? = null) {
        val fromColor = binding.connectButton.backgroundTintList?.defaultColor ?: toColor

        colorAnimator?.cancel()

        if (fromColor == toColor) {
            restore?.let { binding.connectButton.backgroundTintList = it }
            return
        }

        colorAnimator = ValueAnimator.ofObject(ArgbEvaluator(), fromColor, toColor).apply {
            duration = COLOR_FADE_MS

            addUpdateListener { animator ->
                binding.connectButton.backgroundTintList =
                    ColorStateList.valueOf(animator.animatedValue as Int)
            }

            doOnEnd {
                // Put the original multi-state list back once the fade has
                // landed on its color - the flat one used while animating
                // has no pressed/disabled states of its own.
                restore?.let { binding.connectButton.backgroundTintList = it }
            }

            start()
        }
    }

    private fun setLoading(isLoading: Boolean) {
        loading = isLoading

        // Set without animation either way - the label isn't sliding
        // anywhere here. Going in it clears out so the spinner has the
        // button to itself; coming back out it restores "Login", which
        // matters for the paths that stop loading without any result to
        // show (a rejected password, an expired saved session): they'd
        // otherwise leave the button blank. When a result *is* coming,
        // showButtonResult has already claimed the label and animates
        // over this.
        if (isLoading) {
            binding.connectLabel.setCurrentText("")
        } else if (!showingButtonResult) {
            binding.connectLabel.setCurrentText(LABEL_LOGIN)
        }

        binding.connectButton.contentDescription = LABEL_LOGIN
        binding.connectProgress.visibility = if (isLoading) View.VISIBLE else View.GONE
        binding.cancelButton.visibility = if (isLoading) View.VISIBLE else View.GONE
    }

    /**
     * Cancel, while an attempt is in flight: drops the socket and puts the
     * form back as it was. MixerClient lets go of the socket before anything
     * more can come from it (see its onOpen/onMessage), so a handshake that
     * finishes a moment later does not log in behind the user's back.
     */
    private fun cancelAttempt() {
        if (!loading) return
        resumeToken = null
        pendingToken = null
        pendingPassword = ""
        MixerClient.disconnect()
        setLoading(false)
        clearMessage()
    }

    // Reports a failure on the button itself - the spinner gives way to a
    // short label, which holds briefly and then turns back into "Login"
    // so the user can just try again.
    private fun showButtonResult(label: String, isRejection: Boolean) {
        setLoading(false)
        resultHandler.removeCallbacksAndMessages(null)

        showingButtonResult = true
        setButtonLabel(label, rising = true)

        if (isRejection) {
            animateButtonColor(ContextCompat.getColor(this, R.color.mute_active))
        }

        resultHandler.postDelayed({ resetButton() }, RESULT_HOLD_MS)
    }

    private fun resetButton() {
        resultHandler.removeCallbacksAndMessages(null)

        // Only animate back if something was actually showing - otherwise
        // a plain re-entry to the screen would slide "Login" in over
        // itself for no reason.
        if (showingButtonResult) {
            setButtonLabel(LABEL_LOGIN, rising = false)
        } else {
            binding.connectLabel.setCurrentText(LABEL_LOGIN)
            binding.connectButton.contentDescription = LABEL_LOGIN
        }

        showingButtonResult = false

        buttonBackground?.let { animateButtonColor(it.defaultColor, restore = it) }
    }

    private fun clearErrorOnType(
        layout: com.google.android.material.textfield.TextInputLayout
    ): TextWatcher = object : TextWatcher {
        override fun afterTextChanged(s: Editable?) {
            if (layout.error != null) layout.error = null
            if (credentialsRejected || (showingError && !loading)) clearMessage()
        }

        override fun beforeTextChanged(s: CharSequence?, start: Int, count: Int, after: Int) {}
        override fun onTextChanged(s: CharSequence?, start: Int, before: Int, count: Int) {}
    }

    // Required (API 33+) for MixerConnectionService's ongoing notification
    // to actually be visible - best-effort, the foreground service (and so
    // the background-survival fix it provides) still runs without it.
    private fun requestNotificationPermission() {
        if (Build.VERSION.SDK_INT < Build.VERSION_CODES.TIRAMISU) return
        askFor(listOf(Manifest.permission.POST_NOTIFICATIONS))
    }

    /**
     * The permissions CLMix has to ask for at runtime on this phone, each
     * with the words the permissions button uses for it. Everything else the
     * manifest declares (network, Wi-Fi state, the foreground service) is
     * granted at install and cannot be missing, so it is not listed.
     */
    private fun runtimePermissions(): Map<String, String> = buildMap {
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.TIRAMISU) {
            put(Manifest.permission.POST_NOTIFICATIONS, "notifications")
        }
    }

    private fun missingPermissions(): List<String> =
        runtimePermissions().keys.filter {
            ContextCompat.checkSelfPermission(this, it) != PackageManager.PERMISSION_GRANTED
        }

    private fun askFor(permissions: List<String>) {
        val missing = permissions.filter { it in missingPermissions() }
        if (missing.isEmpty()) return

        permissionPrefs().edit()
            .putStringSet(KEY_ASKED, askedPermissions() + missing)
            .apply()
        permissionsLauncher.launch(missing.toTypedArray())
    }

    /**
     * Checks, then asks for whatever is missing. Android stops showing its
     * dialog once a permission has been refused twice - launch() then comes
     * straight back denied without asking anybody - so a permission that
     * has been asked for before and no longer wants a rationale is sent to
     * the app's own settings page instead, the one place left to turn it on.
     */
    private fun onPermissionsTapped() {
        updatePermissionsBadge()

        val missing = missingPermissions()
        if (missing.isEmpty()) return

        val asked = askedPermissions()
        val blocked = missing.any {
            it in asked && !shouldShowRequestPermissionRationale(it)
        }

        if (blocked) {
            startActivity(
                Intent(
                    Settings.ACTION_APPLICATION_DETAILS_SETTINGS,
                    Uri.fromParts("package", packageName, null)
                )
            )
        } else {
            askFor(missing)
        }
    }

    /**
     * The gear's badge, always showing the live answer: a green tick once
     * everything is allowed, a red mark while something is missing. Re-read
     * in onResume, which is what brings it up to date on the way back from
     * the system's app settings. The words go to the button's content description, there
     * being no room for them on screen.
     */
    private fun updatePermissionsBadge() {
        val names = runtimePermissions()
        val missing = missingPermissions()
        val badge = binding.permissionsBadge

        when {
            missing.isEmpty() -> {
                badge.setImageResource(R.drawable.ic_check_circle)
                badge.imageTintList = ColorStateList.valueOf(
                    ContextCompat.getColor(this, R.color.secondary)
                )
                badge.visibility = View.VISIBLE
                binding.permissionsButton.contentDescription =
                    "Permissions: everything CLMix needs is allowed"
            }
            else -> {
                badge.setImageResource(R.drawable.ic_error)
                badge.imageTintList = ColorStateList.valueOf(
                    ContextCompat.getColor(this, R.color.mute_active)
                )
                badge.visibility = View.VISIBLE
                binding.permissionsButton.contentDescription =
                    "Permissions: tap to allow " +
                        missing.joinToString(" and ") { names.getValue(it) }
            }
        }
    }

    private fun permissionPrefs(): SharedPreferences =
        getSharedPreferences(PREFS_PERMISSIONS, MODE_PRIVATE)

    private fun askedPermissions(): Set<String> =
        permissionPrefs().getStringSet(KEY_ASKED, emptySet()) ?: emptySet()

    override fun onResume() {
        super.onResume()
        MixerClient.claimListener(this)
        mdnsDiscovery.start(this)
        openScanWindow()
        updatePermissionsBadge()
        scanHandler.removeCallbacks(savedServerFallback)
        if (savedHost.isNotEmpty() && selectedRow == null && !MixerClient.isConnected) {
            scanHandler.postDelayed(savedServerFallback, SAVED_SERVER_WAIT_MS)
        }
    }

    override fun onPause() {
        super.onPause()
        MixerClient.releaseListener(this)
        mdnsDiscovery.stop()
        // The window closes with the browse that feeds it rather than
        // running on in the background: a deadline that expired while
        // the app was away would otherwise decide, on nothing, that the
        // network has no servers on it.
        scanHandler.removeCallbacksAndMessages(null)
        setScanning(false)
    }

    /**
     * Throws the list away and browses again from nothing, rather than
     * leaving what is already there and waiting for more: a stale row for
     * a desktop that has since been shut down is the one thing a refresh
     * is for, and mDNS only reports a service going away while the browse
     * that found it is still running.
     *
     * The selection goes with it - the row it pointed at is gone - but the
     * host and port it filled in stay, so a login already set up is not
     * undone by asking the network again.
     */
    private fun rescan() {
        selectedRow = null
        discoveredRows.clear()
        TransitionManager.beginDelayedTransition(binding.content, AutoTransition())
        binding.discoveredServers.removeAllViews()
        binding.discoveredServers.visibility = View.GONE

        // start() tears down any browse already running, so there is no
        // stop() to pair with this.
        mdnsDiscovery.start(this)
        openScanWindow()
    }

    /** Spinner on, deadline armed. Idempotent - every path that starts a
     *  browse calls it, and a second call replaces the first's deadline
     *  rather than leaving two of them to fire. */
    private val closeScan = Runnable { closeScanWindow() }

    private fun openScanWindow() {
        scanHandler.removeCallbacks(closeScan)
        setScanning(true)
        scanHandler.postDelayed(closeScan, SCAN_WINDOW_MS)
    }

    private fun closeScanWindow() {
        setScanning(false)
    }

    private fun setScanning(scanning: Boolean) {
        this.scanning = scanning
        binding.discoveredProgress.visibility = if (scanning) View.VISIBLE else View.GONE
        binding.discoveredRefresh.visibility = if (scanning) View.GONE else View.VISIBLE
        updateDiscoveredStatus()
    }

    /** The line in the empty list: still looking, or looked and found
     *  nothing - with the two things worth checking. */
    private fun updateDiscoveredStatus() {
        val status = binding.discoveredStatus
        val visibility = if (discoveredRows.isEmpty()) View.VISIBLE else View.GONE
        status.text = if (scanning) {
            "Looking for CLMix on this Wi-Fi…"
        } else {
            "No servers found. Make sure CLMix is open on the computer and " +
                "that this phone is on the same Wi-Fi."
        }
        status.visibility = visibility
    }

    override fun onDestroy() {
        super.onDestroy()
        // Nothing left to put back once this activity is gone, and the
        // posted callback would outlive it.
        resultHandler.removeCallbacksAndMessages(null)
        scanHandler.removeCallbacksAndMessages(null)
    }

    /**
     * Scrolls whichever field has focus clear of the keyboard.
     *
     * requestRectangleOnScreen walks up to the ScrollView, so this works
     * for any focused field rather than naming the password one - and it
     * does nothing when the field is already visible.
     */
    // Whether the keyboard was up on the previous insets pass, so the
    // scroll runs once when it opens rather than on every frame of the
    // IME animation, which would fight a user scrolling by hand.
    private var imeWasOpen = false

    // Height of the keyboard as last reported, so the scroll below knows
    // how much of the ScrollView is actually behind it.
    private var imeInsetBottom = 0

    private fun scrollFocusedFieldIntoView() {
        val focused = currentFocus ?: return
        val scroller = binding.formScroll

        // Worked out explicitly rather than left to
        // requestRectangleOnScreen: this window does not resize for the
        // keyboard, so the ScrollView's own idea of "on screen" includes
        // the strip the keyboard is sitting on and it concludes there is
        // nothing to do.
        val fieldLocation = IntArray(2)
        val scrollerLocation = IntArray(2)
        focused.getLocationInWindow(fieldLocation)
        scroller.getLocationInWindow(scrollerLocation)

        val fieldBottomInScroller =
            fieldLocation[1] - scrollerLocation[1] + focused.height
        val visibleHeight = scroller.height - imeInsetBottom
        val overlap = fieldBottomInScroller - visibleHeight + FIELD_SCROLL_MARGIN_PX

        if (overlap > 0) {
            scroller.smoothScrollBy(0, overlap)
        }
    }

    private fun attemptConnect() {
        clearFieldErrors()

        if (!credentialsEnabled) {
            showError("Choose a server above, or enter its address manually.")
            return
        }

        val (host, port) = parseAddress(binding.hostInput.text.toString())
        val username = binding.usernameInput.text.toString().trim()
        val password = binding.passwordInput.text.toString()

        var firstBad: View? = null
        if (host.isEmpty() || port == null) {
            setManualFieldsExpanded(true)
            binding.hostLayout.error =
                if (host.isEmpty()) "Enter the server's address" else "The port after \":\" must be a number"
            firstBad = binding.hostInput
        }
        if (username.isEmpty()) {
            binding.usernameLayout.error = "Enter your username"
            firstBad = firstBad ?: binding.usernameInput
        }
        if (password.isEmpty()) {
            binding.passwordLayout.error = "Enter your password"
            firstBad = firstBad ?: binding.passwordInput
        }
        if (firstBad != null || port == null) {
            firstBad?.requestFocus()
            return
        }

        // The name is what finds this server again if its address changes;
        // a typed-in address has none.
        val name = (selectedRow?.tag as? DiscoveredServer)?.name.orEmpty()
        savedHost = host
        savedPort = port.toString()
        savedName = name
        prefs.edit()
            .putString("host", host)
            .putString("port", port.toString())
            .putString("server_name", name)
            .putString("username", username)
            .apply()

        pendingUsername = username
        pendingPassword = password
        resumeToken = null
        startAttempt(host, port, token = null)
    }

    /** Opens the socket for a login - with the password typed into the
     *  form, or with a saved session's [token]. */
    private fun startAttempt(host: String, port: Int, token: String?) {
        scanHandler.removeCallbacks(savedServerFallback)
        // The keyboard down, so the progress, Cancel, and whatever comes
        // back are all in view.
        WindowCompat.getInsetsController(window, binding.root).hide(WindowInsetsCompat.Type.ime())
        pendingToken = token
        pendingAddress = formatAddress(host, port.toString()).ifEmpty { host }

        resetButton()
        setLoading(true)
        showStatus(if (token != null) "Reconnecting..." else "Connecting...")
        MixerClient.connect(host, port)
    }

    /**
     * Starts a local demo session: no server, no console, no network.
     * Goes through exactly the same connect -> login -> auxes sequence a
     * real session does, so nothing downstream of here knows the
     * difference - the demo answers on the wire protocol, in MixerClient
     * (see DemoMixer).
     *
     * REMOVE WITH DEMO MODE.
     */
    private fun enterDemoMode() {
        pendingUsername = "demo"
        pendingPassword = "demo"
        pendingToken = null
        resumeToken = null

        resetButton()
        setLoading(true)
        showStatus("Starting demo...")
        MixerClient.connect(DemoMixer.HOST, 0)
    }

    override fun onConnected() {
        // Cancelled in the meantime.
        if (!loading) return
        val token = pendingToken
        if (token != null) {
            showStatus("Reconnecting...")
            MixerClient.loginWithToken(token)
        } else {
            showStatus("Logging in...")
            MixerClient.login(pendingUsername, pendingPassword)
        }
    }

    override fun onLoginResult(ok: Boolean, message: String?, token: String?) {
        if (!loading) return
        if (ok) {
            // Felt as well as seen: the phone is usually in a hand at the
            // console, with eyes on the desk rather than the screen.
            binding.root.performHapticFeedback(
                if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.R) {
                    HapticFeedbackConstants.CONFIRM
                } else {
                    HapticFeedbackConstants.VIRTUAL_KEY
                }
            )

            // Stays loading until onAuxes navigates away - or until the
            // server rejects the aux list because of the snapshot scope,
            // which arrives at onError below.
            showStatus("Connected")
            if (token != null) {
                SessionStore.saveToken(this, token)
            }

            // An account holding Full Mixer Control starts on it, with the
            // aux screens behind its menu's AUX; everyone else goes
            // straight on to the aux list, which is the only flow that
            // existed before that permission.
            if (MixerClient.mixerControlAllowed) {
                startActivity(Intent(this, MixerControlActivity::class.java))
            } else {
                MixerClient.requestAuxes()
            }
        } else {
            val wasTokenAttempt = pendingToken != null
            pendingToken = null

            if (wasTokenAttempt) {
                // The saved session is no longer valid (most likely the
                // desktop app restarted since it was issued) - drop it so
                // the next launch doesn't keep retrying it, and fall back
                // to the ordinary login form already on screen.
                SessionStore.clear(this)
            }

            setLoading(false)

            if (wasTokenAttempt) {
                // The saved session expired rather than anything being
                // wrong with what's typed on screen - most often the
                // desktop app restarted. Nothing for the user to correct,
                // so this doesn't mark the fields.
                clearMessage()
            } else {
                showError(
                    message ?: "Invalid username or password",
                    rejectedCredentials = true
                )
            }

            MixerClient.disconnect()
        }
    }

    override fun onDisconnected() {
        // Don't talk over a failure that just closed this socket itself -
        // both the message line and the button are already reporting it.
        if (showingError || showingButtonResult) return

        setLoading(false)
        clearMessage()
    }

    // The socket never opened at all (bad host, refused, timed out, ...).
    // The socket never opened - bad address, server not running, wrong
    // network. The specific cause isn't actionable from here, so the
    // button says so plainly for a moment and then offers itself again.
    override fun onConnectionFailed(message: String) {
        // A background resume the user never asked for fails quietly -
        // the login form is already on screen.
        if (pendingToken != null) {
            pendingToken = null
            setLoading(false)
            clearMessage()
            return
        }
        // The button says it in two words for a moment; the line above the
        // fields keeps the longer version, with what to check, until the
        // next attempt.
        showButtonResult("Can't Reach Server", isRejection = false)
        showError(
            "Couldn't reach $pendingAddress. Make sure CLMix is open on the " +
                "computer and that this phone is on the same Wi-Fi."
        )
    }

    // We were connected and logged in, but the next step (e.g. fetching
    // the aux list right after login) came back rejected - most commonly
    // this account's snapshot doesn't match the one currently live on the
    // console. Nothing left to do at this point but let the user retry,
    // so disconnect cleanly rather than leaving a dead login session
    // sitting behind the connect screen.
    override fun onError(message: String) {
        if (message == MixerClient.SNAPSHOT_DENIED) {
            // A standing permissions problem, not a transient failure:
            // this account is scoped to a different snapshot than the one
            // live on the console right now. Called out in red on the
            // button, since retrying as-is will fail the same way.
            showButtonResult("No Snapshot Access", isRejection = true)
            showError(
                "This account can't use the snapshot loaded on the console " +
                    "right now. Ask the sound engineer to give it access."
            )
        } else {
            // Anything else the server rejected is a full sentence
            // already, and too long for the button - it goes on the
            // message line instead.
            setLoading(false)
            showError(message)
        }

        MixerClient.disconnect()
    }

    override fun onAuxes(auxes: List<AuxBus>) {
        // A list the server pushed on its own, landing before Mixer
        // Control has taken over - that account was never asking for one.
        if (MixerClient.mixerControlAllowed) return

        val intent = Intent(this, AuxListActivity::class.java)
        intent.putExtra("auxes", ArrayList(auxes))
        startActivity(intent)
    }

    // Tapping a row fills in the (still-hidden) address field, unlocks
    // username/password now that there's actually a server to log into,
    // and leaves it to the user to type credentials and press Connect -
    // it doesn't auto-connect, since that'd log in without the user
    // explicitly choosing this server when more than one is on the
    // network.
    override fun onServerFound(server: DiscoveredServer) {
        val existing = discoveredRows[server.name]

        maybeResume(server)

        if (existing != null) {
            existing.text = rowLabel(server)
            existing.tag = server
            return
        }

        // Outlined (transparent background, white border) like
        // manual_button/discovered_label until tapped - only the row the
        // user actually picks fills in with the app's blue accent, so the
        // selection itself is what stands out rather than every row.
        val row = MaterialButton(this).apply {
            text = rowLabel(server)
            tag = server
            textSize = 16f
            isAllCaps = false
            gravity = Gravity.CENTER
            elevation = 0f
            cornerRadius = dpToPx(8)
            minHeight = dpToPx(56)
            setPadding(paddingLeft, dpToPx(8), paddingRight, dpToPx(8))
            layoutParams = LinearLayout.LayoutParams(
                LinearLayout.LayoutParams.MATCH_PARENT,
                LinearLayout.LayoutParams.WRAP_CONTENT
            ).apply { bottomMargin = dpToPx(8) }
            setRowSelected(this, selected = false)
            setOnClickListener { selectRow(this, focus = FocusTarget.USERNAME) }
        }

        // "Discovered" itself is always on screen - only the list under it
        // (and so the border wrapping both) grows/shrinks as servers come
        // and go.
        TransitionManager.beginDelayedTransition(binding.content, AutoTransition())
        discoveredRows[server.name] = row
        binding.discoveredServers.addView(row)
        binding.discoveredServers.visibility = View.VISIBLE
        updateDiscoveredStatus()

        // Picked for the user when there is no real choice to make: the
        // server they last logged in to, or - for someone who never has -
        // the only one there is. Never over a row they picked or an
        // address they are typing. The keyboard comes up on the password
        // for a returning user, so signing in is just that and Go; not
        // while their saved session is already resuming on it.
        if (selectedRow == null && !manualOpenedByUser) {
            when {
                isSavedServer(server) -> selectRow(
                    row, focus = if (loading) FocusTarget.NONE else FocusTarget.CREDENTIALS
                )
                savedHost.isEmpty() && discoveredRows.size == 1 ->
                    selectRow(row, focus = FocusTarget.NONE)
            }
        }
    }

    private enum class FocusTarget { NONE, USERNAME, CREDENTIALS }

    /**
     * Makes [row] the server to sign in to: fills the (hidden) address
     * field from it, folds the manual fields away and unlocks the
     * credentials. [FocusTarget.CREDENTIALS] focuses whichever of them is
     * still empty, password first for a remembered username, and raises
     * the keyboard on it.
     */
    private fun selectRow(row: MaterialButton, focus: FocusTarget) {
        val server = row.tag as? DiscoveredServer ?: return
        scanHandler.removeCallbacks(savedServerFallback)

        selectedRow?.let { setRowSelected(it, selected = false) }
        setRowSelected(row, selected = true)
        selectedRow = row

        setManualFieldsExpanded(false)
        binding.hostInput.setText(formatAddress(server.host, server.port.toString()))
        setCredentialsEnabled(true)

        val field = when (focus) {
            FocusTarget.NONE -> null
            FocusTarget.USERNAME -> binding.usernameInput
            FocusTarget.CREDENTIALS ->
                if (binding.usernameInput.text.isNullOrEmpty()) binding.usernameInput
                else binding.passwordInput
        }
        field?.requestFocus()
        if (focus == FocusTarget.CREDENTIALS && field != null) {
            WindowCompat.getInsetsController(window, field).show(WindowInsetsCompat.Type.ime())
        }
    }

    /** A row's two lines: the name the server announces, and under it,
     *  smaller, where it is - tagged when it is the one last used. */
    private fun rowLabel(server: DiscoveredServer): CharSequence {
        val detail = buildString {
            append(server.host).append(":").append(server.port)
            if (isSavedServer(server)) append("  ·  Last used")
        }
        return SpannableStringBuilder(server.name).apply {
            append("\n")
            val start = length
            append(detail)
            setSpan(RelativeSizeSpan(0.78f), start, length, Spanned.SPAN_EXCLUSIVE_EXCLUSIVE)
        }
    }

    override fun onServerLost(name: String) {
        val row = discoveredRows.remove(name) ?: return

        if (row === selectedRow) selectedRow = null

        TransitionManager.beginDelayedTransition(binding.content, AutoTransition())
        binding.discoveredServers.removeView(row)

        if (discoveredRows.isEmpty()) {
            binding.discoveredServers.visibility = View.GONE
        }
        updateDiscoveredStatus()
    }

    // Unselected: transparent fill with a plain outline, matching the
    // discovered/manual boxes around it. Selected: filled with the app's
    // blue accent (colorPrimary) so the chosen server stands out. Every
    // color here comes from the color resources rather than a literal.
    private fun setRowSelected(row: MaterialButton, selected: Boolean) {
        if (selected) {
            row.strokeWidth = 0
            row.backgroundTintList = ColorStateList.valueOf(
                ContextCompat.getColor(row.context, R.color.primary)
            )
            row.setTextColor(ContextCompat.getColor(row.context, R.color.on_primary))
        } else {
            row.strokeWidth = dpToPx(1)
            row.strokeColor = ColorStateList.valueOf(
                ContextCompat.getColor(row.context, R.color.login_outline)
            )
            row.backgroundTintList = ColorStateList.valueOf(Color.TRANSPARENT)
            row.setTextColor(ContextCompat.getColor(row.context, R.color.on_surface))
        }
    }

    private fun dpToPx(dp: Int): Int = (dp * resources.displayMetrics.density).toInt()

    companion object {
        /**
         * How long the spinner says it is looking before the empty list
         * says it found nothing. Announcement on a quiet network is
         * usually answered inside a second or two; discovery keeps
         * browsing after this either way, so a late server still turns
         * up. Manual entry no longer waits on it. Matches the iOS
         * ConnectView's own scan window.
         */
        private const val SCAN_WINDOW_MS = 10_000L

        // How long a returning user's server gets to turn up in the list
        // before it is taken to be one typed in by hand (savedServerFallback).
        private const val SAVED_SERVER_WAIT_MS = 3_000L

        private const val DEFAULT_PORT = "8765"

        // Which permissions have ever been asked for, so onPermissionsTapped
        // can tell "never asked" from "refused for good" - Android reports
        // both as no rationale wanted.
        private const val PREFS_PERMISSIONS = "permissions"
        private const val KEY_ASKED = "asked"

        // How long a failure stays on the button before it turns back
        // into "Login".
        private const val RESULT_HOLD_MS = 5000L
        private const val COLOR_FADE_MS = 250L
        // A little breathing room above the keyboard rather than the field
// sitting flush against it.
private const val FIELD_SCROLL_MARGIN_PX = 48

private const val LABEL_LOGIN = "Log In"
    }
}

// The tablet form panel's insets, as on the iPad, and the widest the form
// is let grow in an upright tablet's full-width bottom panel.
private const val PANEL_PADDING_H_DP = 40
private const val PANEL_PADDING_V_DP = 48
private const val PANEL_FORM_MAX_WIDTH_DP = 480

// The corner controls' height (48dp) and their margin (20dp), with a little
// over: how far the phone form's end is held up off the bottom of the screen.
private const val CORNER_CLEARANCE_DP = 72
