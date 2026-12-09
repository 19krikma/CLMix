package com.clmix

import android.animation.Animator
import android.animation.AnimatorListenerAdapter
import android.animation.ValueAnimator
import android.content.Intent
import android.content.res.Configuration
import android.content.res.ColorStateList
import android.os.Build
import android.os.Bundle
import android.os.Handler
import android.os.Looper
import android.text.InputFilter
import android.text.InputType
import android.util.TypedValue
import android.view.WindowManager
import android.view.DragEvent
import android.view.HapticFeedbackConstants
import android.view.GestureDetector
import android.view.Gravity
import android.view.MotionEvent
import android.view.Surface
import android.view.View
import android.view.ViewGroup
import android.view.animation.DecelerateInterpolator
import android.widget.EditText
import android.widget.ImageButton
import android.widget.FrameLayout
import android.widget.LinearLayout
import android.widget.Toast
import androidx.appcompat.app.AlertDialog
import androidx.appcompat.app.AppCompatActivity
import androidx.coordinatorlayout.widget.CoordinatorLayout
import androidx.drawerlayout.widget.DrawerLayout
import androidx.core.content.ContextCompat
import androidx.core.view.GravityCompat
import androidx.core.view.isVisible
import androidx.core.view.updateLayoutParams
import androidx.core.view.updatePadding
import androidx.core.view.WindowCompat
import androidx.core.view.WindowInsetsCompat
import androidx.core.view.WindowInsetsControllerCompat
import androidx.recyclerview.widget.GridLayoutManager
import androidx.recyclerview.widget.LinearLayoutManager
import androidx.recyclerview.widget.RecyclerView
import com.google.android.material.bottomsheet.BottomSheetBehavior
import com.clmix.databinding.ActivityMixerBinding

private const val STATE_AUX_INDEX = "auxIndex"
private const val STATE_AUX_NAME = "auxName"
private const val STATE_BANK = "bank"

// Bank buttons per row in the pull-down panel. Four keeps a typical
// name readable at phone width while still showing a couple of dozen
// banks without scrolling.
private const val BANK_COLUMNS = 4


// Bank panel open/close. Deliberately well under Android's own 200ms
// "short" duration: this is a control being operated mid-show, not a
// screen transition, so it only has to take the hard edge off the
// strips jumping - any longer reads as waiting for the panel.
private const val BANK_PANEL_ANIM_MS = 100L

// The landscape side panel sliding out and back. A touch longer than
// the bank panel above: this one travels the width of itself rather
// than unfolding in place, and at 100ms that reads as a jump.
private const val PANEL_ANIM_MS = 180L


// Longest personal label the rename dialog accepts, matching the
// server's own MAX_CHANNEL_NAME cap (services/remote_server.py) so the
// field cannot take text the server would silently trim off.
private const val MAX_PERSONAL_NAME_LENGTH = 32

// How much of the screen the expanded aux sheet covers. Enough to show
// a handful of mixes at once, short of swallowing the whole display -
// the strips behind it stay partly visible, which is the point of it
// floating over them rather than replacing them.
private const val AUX_SHEET_SCREEN_FRACTION = 0.55f

// The server's own caps on a custom bank set (UserStore in
// services/user_store.py), so the editor cannot build something the
// server would quietly cut short.
private const val MAX_CUSTOM_BANKS = 32
private const val MAX_BANK_NAME_LENGTH = 32

class MixerActivity : AppCompatActivity(), MixerClientListener {
    private lateinit var binding: ActivityMixerBinding
    private lateinit var profileHeader: ProfileHeader
    private lateinit var adapter: ChannelAdapter
    private var auxIndex: Int = -1

    // Null means "All". Tracked (rather than just read off the spinner)
    // so it can be carried across the activity rebuild a light/dark
    // switch causes - the spinner's own saved state can't restore it,
    // since its adapter isn't populated until onBanks arrives well after
    // the view hierarchy is restored.
    private var selectedBank: String? = null

    private var smoothEnabled = false
    private val draggingChannels = mutableSetOf<Int>()
    private val dragReleasedAt = mutableMapOf<Int, Long>()
    // Kept so switchAux() can look up the incoming bus's width - the
    // drawer hands over an AuxBus, but a rebuild restores only auxIndex.
    private var auxBuses: List<AuxBus> = emptyList()
    private var auxAdapter: AuxAdapter? = null
    // The aux sheet's active users, kept current while this screen is up.
    private val auxUsersObserver: (Map<Int, List<AuxUser>>) -> Unit = { users ->
        auxAdapter?.users = users
    }
    private lateinit var bankAdapter: BankAdapter
    private var bankPanelAnimator: ValueAnimator? = null
    private var auxSheet: BottomSheetBehavior<android.widget.LinearLayout>? = null
    // Guards the scroll-to-selection so it runs once per opening rather
    // than on every frame of the drag, which would fight the finger.
    private var auxListScrolled = false

    // Landscape only. The bars fold away by default there, since that is
    // the orientation where they cost the most - portrait always shows
    // them and never shows the toggle.
    private var chromeVisible = true
    private var panSheet: PanBottomSheet? = null
    private var presetSaveSheet: PresetSaveBottomSheet? = null
    private var presetLoadSheet: PresetLoadBottomSheet? = null
    private var presetManageSheet: PresetManageBottomSheet? = null

    // Bank edit mode (the pencil under the bank grid). Only ever on for
    // an account holding personalization. While on, the grid ends in a
    // "+" bank, the strips are led by a "+" channel, and both banks and
    // strips are reordered by holding and dragging.
    private var bankEditing = false
    // This account's banks with their channels, and the desk's channel
    // list to pick from - both from onCustomBanks. Edits are applied here
    // first and the whole set sent, so a run of quick changes each builds
    // on the last rather than on whatever the server last said.
    private var customBanks: List<CustomBank> = emptyList()
    private var customBanksLoaded = false
    private var bankCatalog: List<BankChannel> = emptyList()
    // Saves sent and not yet answered. Replies to all but the last are
    // stale by the time they land, so they are not allowed to overwrite
    // the newer set already on screen.
    private var pendingBankSaves = 0
    private var bankChannelsSheet: BankChannelsBottomSheet? = null
    private lateinit var channelDrag: ReorderDrag
    private lateinit var bankDrags: List<ReorderDrag>

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        binding = ActivityMixerBinding.inflate(layoutInflater)
        setContentView(binding.root)
        enterFullScreen()

        // Above the aux sheet (elevation 12dp), which slides up from
        // behind it: the strip is the bottom edge, and the sheet's handle
        // peeks out just over it.
        binding.snapshotBar.root.elevation = 14 * resources.displayMetrics.density

        // Prefer the saved state over the intent extras: switching aux
        // from the drawer updates these fields but not the intent that
        // started this activity, so a rebuild (a light/dark switch, or
        // the phone's own at sunset) would otherwise silently drop the
        // user back on whichever aux they first opened.
        auxIndex = savedInstanceState?.getInt(STATE_AUX_INDEX)
            ?: intent.getIntExtra("auxIndex", -1)
        title = savedInstanceState?.getString(STATE_AUX_NAME)
            ?: intent.getStringExtra("auxName") ?: "Aux"
        selectedBank = savedInstanceState?.getString(STATE_BANK)

        @Suppress("UNCHECKED_CAST")
        val auxes = intent.getSerializableExtra("auxes") as? ArrayList<AuxBus> ?: arrayListOf()
        auxBuses = auxes

        adapter = ChannelAdapter(
            onLevelChanged = { channel, db -> MixerClient.setLevel(channel, db) },
            onDragStart = { channel -> draggingChannels.add(channel) },
            onDragEnd = { channel ->
                draggingChannels.remove(channel)
                dragReleasedAt[channel] = System.currentTimeMillis()
            },
            onPanButtonClicked = { channel -> showPanSheet(channel) },
            onMuteToggled = { channel, muted -> MixerClient.setMute(channel, muted) },
            onNameLongPressed = if (MixerClient.personalizationAllowed) {
                { channel -> showPersonalNameDialog(channel) }
            } else {
                // Left null rather than guarded inside the callback, so
                // an account without the permission has no long-press
                // target at all instead of one that eats the gesture.
                null
            }
        )

        binding.channelRecycler.layoutManager =
            LinearLayoutManager(this, LinearLayoutManager.HORIZONTAL, false)
        binding.channelRecycler.adapter = adapter

        // enterFullScreen() below hides the system bars asynchronously,
        // after this recycler's first layout pass - so its height grows
        // once they're gone. Any channel whose fader never happens to
        // rebind afterwards (see ChannelAdapter.syncAllFaderWidths) would
        // otherwise stay measured against the smaller, bars-visible
        // height forever.
        binding.channelRecycler.addOnLayoutChangeListener { _, _, top, _, bottom, _, oldTop, _, oldBottom ->
            if (bottom - top != oldBottom - oldTop) {
                adapter.syncAllFaderWidths(binding.channelRecycler)

                // The strips themselves were measured against the old
                // height and RecyclerView will happily reuse them at that
                // size - which pushes whatever is at the bottom of a
                // strip (the Mute button) past the recycler's edge. A
                // rebind alone is not enough; the item views have to be
                // asked to measure again. Posted because this fires
                // during a layout pass, where a synchronous
                // requestLayout() is swallowed - the same reason
                // syncFaderWidth defers its own.
                binding.channelRecycler.post {
                    for (i in 0 until binding.channelRecycler.childCount) {
                        binding.channelRecycler.getChildAt(i).requestLayout()
                    }
                }
            }
        }

        bankAdapter = BankAdapter(
            onClick = { bank ->
                // Fold away on pick: the panel exists to make the choice,
                // and leaving it open would keep a third of the faders
                // pushed off screen after the choice is made. Not while
                // editing, where picking a bank is choosing which one to
                // work on, and the panel is where that work happens.
                if (!bankEditing) {
                    setBanksExpanded(false)
                    closeLandscapePanel()
                }

                if (bank != selectedBank) {
                    selectedBank = bank
                    bankAdapter.selectedBank = bank
                    MixerClient.selectBank(bank)
                }

                updateAddChannelTile()
            },
            onAddClicked = { startNewBank() },
            onStartDrag = { view, position ->
                bankDrags.firstOrNull { it.owns(view) }?.start(view, position)
            }
        )

        // A grid rather than a row: a console can report a couple of dozen
        // banks, and a single scrolling line would put most of them off
        // the edge - the point of the panel is seeing them all at once.
        binding.bankRecycler.layoutManager = GridLayoutManager(this, BANK_COLUMNS)
        binding.bankRecycler.adapter = bankAdapter

        if (isLargeScreen()) {
            moveBanksIntoTopBar(
                binding.topBar, binding.topBarSpacer, binding.bankPanel, binding.bankRecycler
            )

            // Edit beside the banks rather than under them: a row of its
            // own would double the box's height for one pencil. The hint
            // comes in beside it while editing, and takes no room
            // otherwise (see setBankEditing).
            binding.bankPanel.orientation = LinearLayout.HORIZONTAL
            binding.bankPanel.gravity = Gravity.CENTER_VERTICAL
            binding.bankRecycler.updateLayoutParams<LinearLayout.LayoutParams> {
                width = 0
                weight = 1f
            }
            binding.bankEditRow.updateLayoutParams<LinearLayout.LayoutParams> {
                width = ViewGroup.LayoutParams.WRAP_CONTENT
            }
            binding.bankEditRow.updatePadding(
                left = 0, right = (4 * resources.displayMetrics.density).toInt(), bottom = 0
            )
            binding.bankEditHint.updateLayoutParams<LinearLayout.LayoutParams> {
                width = ViewGroup.LayoutParams.WRAP_CONTENT
                weight = 0f
                marginEnd = (8 * resources.displayMetrics.density).toInt()
            }
            binding.bankEditHint.visibility = View.GONE
        }

        binding.bankToggle.setOnClickListener {
            setBanksExpanded(binding.bankPanel.visibility != View.VISIBLE)
        }

        setUpBankEditing()

        binding.menuButton.setOnClickListener {
            binding.drawerLayout.openDrawer(GravityCompat.START)
        }


        // The landscape sidebar carries its own copies of the top bar's
        // controls rather than the bar being moved: the bar is still
        // what portrait uses, and two listeners onto the same actions is
        // less to go wrong than one view re-parented between two
        // layouts on every rotation.
        binding.sidebarMenuButton.setOnClickListener { toggleLandscapePanel(Panel.MENU) }
        binding.sosButton.setOnClickListener { Sos.showOptions(this) }
        binding.sidebarSosButton.setOnClickListener { Sos.showOptions(this) }
        binding.sidebarAuxButton.setOnClickListener { toggleLandscapePanel(Panel.AUX) }
        binding.sidebarBankButton.setOnClickListener { toggleLandscapePanel(Panel.BANK) }
        binding.sidebarSmoothButton.setOnClickListener {
            smoothEnabled = !smoothEnabled
            adapter.smoothEnabled = smoothEnabled
            updateSmoothButtonAppearance()
        }
        binding.landscapeScrim.setOnClickListener { closeLandscapePanel() }
        binding.root.addOnLayoutChangeListener(sidebarSideOnLayout)

        binding.auxSheetRecycler.layoutManager = LinearLayoutManager(this)
        auxAdapter = AuxAdapter(auxes) { aux ->
            closeLandscapePanel()
            switchAux(aux)
        }
        binding.auxSheetRecycler.adapter = auxAdapter

        // An explicit height rather than wrap_content. Left to wrap, the
        // sheet measured its list at a fraction of one row and ended up
        // barely taller than its own handle - so "collapsed" still showed
        // part of the list and covered the Mute buttons. A fixed fraction
        // of the screen also gives the list a bound to scroll within when
        // a console has more auxes than fit.
        binding.auxSheet.layoutParams.height =
            (resources.displayMetrics.heightPixels * AUX_SHEET_SCREEN_FRACTION).toInt()

        auxSheet = BottomSheetBehavior.from(binding.auxSheet).apply {
            // Never dismissable: collapsed, this sheet is the label that
            // names the live mix, so there is no state where it should
            // not be on screen.
            isHideable = false

            // Set in code as well as XML, and the state forced once the
            // sheet has actually been laid out - asking for a state
            // before that happens is silently dropped, which left the
            // sheet sitting at its expanded height over the strips.
            // BottomSheetBehavior adds the bottom gesture inset to the
            // peek height by default, to keep a collapsed sheet clear of
            // the navigation pill. Here that made the collapsed sheet
            // taller than the space the strips reserve for it, so it sat
            // over the Mute buttons. This screen already draws
            // edge-to-edge with the bars hidden, so the peek is exactly
            // what is asked for and the reservation matches it.
            isGestureInsetBottomIgnored = true
            peekHeight = resources.getDimensionPixelSize(R.dimen.mixer_bottom_reserve)
            binding.auxSheet.post { state = BottomSheetBehavior.STATE_COLLAPSED }

            addBottomSheetCallback(object : BottomSheetBehavior.BottomSheetCallback() {
                override fun onStateChanged(sheet: View, newState: Int) {}

                override fun onSlide(sheet: View, offset: Float) {
                    // The moment it starts to move, so the list is
                    // already in the right place by the time it is
                    // readable rather than jumping once it settles.
                    if (offset > 0f && !auxListScrolled) {
                        auxListScrolled = true
                        scrollAuxListToSelection()
                    } else if (offset == 0f) {
                        auxListScrolled = false
                    }
                }
            })

            addBottomSheetCallback(object : BottomSheetBehavior.BottomSheetCallback() {
                override fun onStateChanged(sheet: View, newState: Int) {
                    if (newState == BottomSheetBehavior.STATE_EXPANDED ||
                        newState == BottomSheetBehavior.STATE_COLLAPSED
                    ) {
                        setAuxArrows(newState == BottomSheetBehavior.STATE_EXPANDED)
                    }
                }

                override fun onSlide(sheet: View, offset: Float) {
                    // Turn with the drag rather than snapping at the end,
                    // so the arrows track the finger while it moves.
                    setAuxArrowRotation(offset * 180f)
                }
            })
        }

        // Dragging the handle is BottomSheetBehavior's own doing; this
        // only adds the tap, which it does not provide.
        binding.auxHandle.setOnClickListener {
            val opening = auxSheet?.state != BottomSheetBehavior.STATE_EXPANDED

            if (opening) {
                auxListScrolled = true
                scrollAuxListToSelection()
            }

            auxSheet?.state = if (opening) {
                BottomSheetBehavior.STATE_EXPANDED
            } else {
                BottomSheetBehavior.STATE_COLLAPSED
            }
        }

        // Only accounts with Preset Access (Setup > Accounts on desktop)
        // get this button at all - the server enforces the same check
        // independently, but there's no point showing an action that
        // would just come back as an error.
        binding.presetsButton.visibility = if (MixerClient.presetsAllowed) View.VISIBLE else View.GONE

        adapter.muteSupported = MixerClient.muteAllowed
        applyAuxWidth()
        showCurrentAux()
        applyOrientation()
        binding.presetsButton.setOnClickListener { togglePresetsExpanded() }
        binding.presetSaveButton.setOnClickListener { showPresetSaveSheet() }
        binding.presetLoadButton.setOnClickListener { showPresetLoadSheet() }

        // Channels slides back to Mixer Control, which an account holding
        // it logged in to and which sits two down from here with the aux
        // list in between - so CLEAR_TOP rather than finish(), which
        // would only reach the list. SINGLE_TOP with it so the screen
        // already down there is resumed rather than built again.
        bindModeButtons(binding.modeButtons, MixScreen.AUX) {
            closeMenu()
            dismissPanSheet()
            startActivity(
                Intent(this, MixerControlActivity::class.java).addFlags(
                    Intent.FLAG_ACTIVITY_CLEAR_TOP or Intent.FLAG_ACTIVITY_SINGLE_TOP
                )
            )
            slideToChannels()
        }

        binding.chatButton.setOnClickListener {
            closeMenu()
            dismissPanSheet()
            startActivity(Intent(this, ChatActivity::class.java))
        }

        binding.logoutButton.setOnClickListener { logout() }

        binding.feedbackButton.setOnClickListener {
            closeMenu()
            dismissPanSheet()
            startActivity(Intent(this, FeedbackActivity::class.java))
        }

        profileHeader = ProfileHeader(binding.profileHeader) {
            closeMenu()
            dismissPanSheet()
            startActivity(Intent(this, ProfileActivity::class.java))
        }

        binding.smoothButton.setOnClickListener {
            smoothEnabled = !smoothEnabled
            adapter.smoothEnabled = smoothEnabled
            updateSmoothButtonAppearance()
        }
        updateSmoothButtonAppearance()
    }

    override fun onConfigurationChanged(newConfig: Configuration) {
        super.onConfigurationChanged(newConfig)
        applyOrientation()
    }

    /** Every layout re-checks which edge the camera is on, which is what
     *  catches a flip from one landscape to the other. */
    private val sidebarSideOnLayout =
        View.OnLayoutChangeListener { _, _, _, _, _, _, _, _, _ -> applySidebarSide() }

    private fun currentRotation(): Int = if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.R) {
        display?.rotation ?: Surface.ROTATION_0
    } else {
        @Suppress("DEPRECATION")
        windowManager.defaultDisplay.rotation
    }

    /**
     * Landscape folds both bars away for good and moves what they held
     * into a strip down the edge the selfie camera is on; portrait is
     * unchanged.
     *
     * That edge is the one place a landscape screen cannot hold a fader
     * anyway, so the strip costs nothing - which is the whole reason the
     * controls go there rather than back across the top.
     */
    private fun applyOrientation() {
        // Phones only. A tablet on its side still has a phone's worth of
        // height, so it keeps the portrait layout - bars, banks and all.
        val landscape = usesSidebar()

        // Closed before anything moves: a drawer cannot be taken out
        // from under itself while it is open.
        closeMenu()
        closeLandscapePanel(animate = false)
        hostMenu(inPanel = landscape)
        binding.landscapeSidebar.isVisible = landscape

        if (landscape) {
            // Forced, because the edge may not have changed since the
            // last landscape even though everything else just did.
            appliedCameraOnRight = null
            applySidebarSide()
        } else {
            appliedCameraOnRight = null
            binding.mixerColumn.updatePadding(left = 0, right = 0)
        }

        // The adapters follow whichever list is on screen. Moved rather
        // than duplicated: one RecyclerView may hold an adapter at a
        // time, and two copies of the aux list would be two things to
        // keep in step with the console.
        if (landscape) {
            binding.auxSheetRecycler.adapter = null
            binding.bankRecycler.adapter = null
        } else {
            binding.landscapePanelRecycler.adapter = null
            binding.auxSheetRecycler.adapter = auxAdapter
            binding.bankRecycler.adapter = bankAdapter
        }

        // Turning the phone gives the strips the whole height, which is
        // the point of landscape.
        chromeVisible = !landscape
        applyChrome()

        // On a tablet the banks are always out, in the top bar (see
        // onCreate), so there is nothing for the arrow to do.
        val large = isLargeScreen()
        binding.bankToggle.isVisible = !large
        if (large) setBanksExpanded(true)

        // A tablet on its side keeps the menu docked down the left, so
        // the button that slides it out has nothing to do. The drawer's
        // main child is the CoordinatorLayout around the column, so the
        // aux sheet moves with the strips, beside the menu.
        val docked = wantsDockedMenu()
        setSideMenuDocked(
            binding.drawerLayout, binding.menuContent, binding.mixerColumn.parent as View, docked
        )
        binding.menuButton.isVisible = !docked
    }

    /** Whether this screen folds its bars into the landscape side strip. */
    private fun usesSidebar(): Boolean =
        resources.configuration.orientation == Configuration.ORIENTATION_LANDSCAPE &&
            !isLargeScreen()


    /**
     * Which edge the selfie camera is on, and so which edge the sidebar
     * belongs on.
     *
     * The cutout is the authority where the phone reports one. It often
     * does not while the app is drawing edge to edge behind it, so the
     * fallback is the rotation itself: the natural top of the phone -
     * the edge the camera is in - lands on the right at ROTATION_270 and
     * on the left at ROTATION_90.
     */
    // Which edge the sidebar is currently built for. Null until the
    // first landscape layout.
    private var appliedCameraOnRight: Boolean? = null

    /**
     * Puts the sidebar, the panel and the chevrons on whichever edge the
     * camera is on now.
     *
     * Driven off the layout rather than off a rotation callback.
     * Turning the phone end for end - landscape one way to landscape the
     * other - changes nothing in the Configuration (same orientation,
     * same size, same density), so onConfigurationChanged never fires
     * for it; and DisplayManager's own callback can arrive before the
     * display has finished reporting its new rotation, which makes it
     * compare equal to the last one and drop the change on the floor.
     * That is exactly what left the sidebar stuck on the wrong edge.
     *
     * A rotation always lays the window out again, so every layout
     * checks the edge against what is actually applied. A no-op when
     * nothing moved, which is nearly always.
     */
    private fun applySidebarSide() {
        if (!usesSidebar()) return

        val onRight = cameraOnRight()

        if (appliedCameraOnRight == onRight) return

        appliedCameraOnRight = onRight

        // The open panel belongs to the edge it came out of - its
        // margin and its hidden offset are both that edge's - so it
        // goes away rather than being dragged across the screen.
        closeLandscapePanel(animate = false)

        val edge = if (onRight) Gravity.END else Gravity.START
        val sidebar = resources.getDimensionPixelSize(R.dimen.landscape_sidebar_width)

        binding.landscapeSidebar.updateLayoutParams<CoordinatorLayout.LayoutParams> {
            gravity = edge
        }
        // Inset by the sidebar's width so the panel comes out beside it
        // rather than under it - the sidebar is what closes the panel
        // again, so it cannot be the thing the panel covers.
        binding.landscapePanel.updateLayoutParams<CoordinatorLayout.LayoutParams> {
            gravity = edge
            marginStart = if (onRight) 0 else sidebar
            marginEnd = if (onRight) sidebar else 0
        }

        // The chevrons point away from their own edge - into the
        // screen, the way the panel will travel. Mirrored rather than a
        // second drawable, so there is one glyph to keep.
        val flip = if (onRight) 1f else -1f
        binding.sidebarAuxArrow.scaleX = flip
        binding.sidebarBankArrow.scaleX = flip

        // The strips stop at the sidebar rather than running under it: a
        // fader half behind a button is one that cannot be grabbed by
        // its bottom half.
        binding.mixerColumn.updatePadding(
            left = if (onRight) 0 else sidebar,
            right = if (onRight) sidebar else 0
        )
    }

    private fun cameraOnRight(): Boolean {
        val cutout = window.decorView.rootWindowInsets?.displayCutout

        if (cutout != null) {
            if (cutout.safeInsetRight > 0) return true
            if (cutout.safeInsetLeft > 0) return false
        }

        return currentRotation() != Surface.ROTATION_90
    }

    /** The sidebar's Fine carries the same on/off look as the top
     *  bar's, since they are the same control in two places - green
     *  when on, which is the one place in the app that colour means
     *  "this is armed" rather than "this is selected". */
    private fun updateSidebarSmoothAppearance() {
        val on = smoothEnabled
        binding.sidebarSmoothButton.backgroundTintList = ColorStateList.valueOf(
            ContextCompat.getColor(
                this, if (on) R.color.secondary else R.color.mute_inactive
            )
        )
        binding.sidebarSmoothButton.setTextColor(
            ContextCompat.getColor(
                this, if (on) R.color.on_secondary else R.color.on_mute_inactive
            )
        )
    }

    private enum class Panel { MENU, AUX, BANK }

    /**
     * Puts the menu away wherever it currently is.
     *
     * Not closeDrawer(START) any more: in landscape the menu has been
     * lifted out of the drawer (see hostMenu), and asking a DrawerLayout
     * to close a drawer it no longer has throws.
     */
    private fun closeMenu() {
        binding.drawerLayout.closeMenuDrawer()

        closeLandscapePanel()
    }

    /**
     * Moves the drawer's content between the drawer and the sidebar's
     * panel, rather than keeping two copies of it in step.
     *
     * A DrawerLayout drawer always slides to the screen's own edge and
     * draws over the content, which in landscape means over the sidebar
     * that opened it - and from the wrong edge besides, when the camera
     * is on the right. The panel already comes out of the correct side
     * and already stops short of the sidebar, so landscape borrows it.
     */
    private fun hostMenu(inPanel: Boolean) {
        // Docked for good on a tablet (see onCreate) - neither the drawer
        // nor the panel gets it back.
        if (isLargeScreen()) return

        val menu = binding.menuContent
        val host = binding.landscapePanelMenuHost

        if (inPanel) {
            if (menu.parent === host) return

            binding.drawerLayout.removeView(menu)
            host.addView(
                menu,
                FrameLayout.LayoutParams(
                    FrameLayout.LayoutParams.MATCH_PARENT,
                    FrameLayout.LayoutParams.MATCH_PARENT
                )
            )

            // DrawerLayout hides a closed drawer by setting the view
            // itself INVISIBLE, and that sticks to the view when it is
            // carried over here - so a menu that has been through the
            // drawer at any point arrives in the panel already hidden.
            // Turning the phone from one landscape to the other goes
            // through portrait, which is exactly that trip, and is why
            // the panel came back empty afterwards.
            menu.isVisible = true
            return
        }

        if (menu.parent === binding.drawerLayout) return

        host.removeView(menu)
        binding.drawerLayout.addView(
            menu,
            DrawerLayout.LayoutParams(
                resources.getDimensionPixelSize(R.dimen.side_menu_width),
                DrawerLayout.LayoutParams.MATCH_PARENT,
                Gravity.START
            )
        )
    }

    private var openPanel: Panel? = null

    private fun toggleLandscapePanel(panel: Panel) {
        if (openPanel == panel) {
            closeLandscapePanel()
            return
        }

        if (panel != Panel.BANK) setBankEditing(false)

        openPanel = panel
        binding.landscapeBankEditRow.isVisible =
            panel == Panel.BANK && MixerClient.personalizationAllowed
        binding.landscapePanelTitle.text = when (panel) {
            Panel.MENU -> "MENU"
            Panel.AUX -> "AUX"
            Panel.BANK -> "BANK"
        }

        binding.landscapePanelMenuHost.isVisible = panel == Panel.MENU
        binding.landscapePanelRecycler.isVisible = panel != Panel.MENU

        if (panel != Panel.MENU) {
            binding.landscapePanelRecycler.layoutManager = if (panel == Panel.AUX) {
                LinearLayoutManager(this)
            } else {
                GridLayoutManager(this, BANK_COLUMNS)
            }
            binding.landscapePanelRecycler.adapter =
                if (panel == Panel.AUX) auxAdapter else bankAdapter
        }

        binding.landscapeScrim.isVisible = true
        binding.landscapePanel.isVisible = true

        // Off its own edge and back, so it reads as coming out from
        // under the sidebar whichever side that is on.
        val hidden = hiddenPanelOffset()
        binding.landscapePanel.translationX = hidden
        binding.landscapePanel.animate()
            .translationX(0f)
            .setDuration(PANEL_ANIM_MS)
            .start()
    }

    /** Far enough to clear its own width and the sidebar it is inset
     *  by, so it is off the screen rather than behind the strip. */
    private fun hiddenPanelOffset(): Float {
        val distance = resources.getDimensionPixelSize(R.dimen.landscape_panel_width) +
            resources.getDimensionPixelSize(R.dimen.landscape_sidebar_width)

        return if (cameraOnRight()) distance.toFloat() else -distance.toFloat()
    }

    private fun closeLandscapePanel(animate: Boolean = true) {
        setBankEditing(false)

        if (openPanel == null) {
            binding.landscapePanel.isVisible = false
            binding.landscapeScrim.isVisible = false
            return
        }

        openPanel = null
        binding.landscapeScrim.isVisible = false

        val hidden = hiddenPanelOffset()

        if (!animate) {
            binding.landscapePanel.animate().cancel()
            binding.landscapePanel.translationX = hidden
            binding.landscapePanel.isVisible = false
            return
        }

        binding.landscapePanel.animate()
            .translationX(hidden)
            .setDuration(PANEL_ANIM_MS)
            .withEndAction { binding.landscapePanel.isVisible = false }
            .start()
    }

    private fun applyChrome() {
        binding.topBar.visibility = if (chromeVisible) View.VISIBLE else View.GONE
        binding.auxSheet.visibility = if (chromeVisible) View.VISIBLE else View.GONE
        // Goes with the bars on a phone on its side, where every bit of
        // height is the faders'.
        binding.snapshotBar.root.visibility = if (chromeVisible) View.VISIBLE else View.GONE

        // The column reserves a strip for the collapsed aux sheet; with
        // the sheet gone that reservation is just wasted fader travel.
        binding.mixerColumn.updatePadding(
            bottom = if (chromeVisible) {
                resources.getDimensionPixelSize(R.dimen.mixer_bottom_reserve)
            } else {
                0
            }
        )

        if (!chromeVisible) {
            // Neither panel should be left open behind a hidden bar,
            // where nothing could close it.
            setBanksExpanded(false)
            auxSheet?.state = BottomSheetBehavior.STATE_COLLAPSED
        }
    }

    override fun onSaveInstanceState(outState: Bundle) {
        super.onSaveInstanceState(outState)
        outState.putInt(STATE_AUX_INDEX, auxIndex)
        outState.putString(STATE_AUX_NAME, title?.toString())
        outState.putString(STATE_BANK, selectedBank)
    }

    override fun onMeters(sequence: Long, meters: Map<Int, MeterLevels>) {
        adapter.updateMeters(sequence, meters, binding.channelRecycler)
    }

    private fun updateSmoothButtonAppearance() {
        updateSidebarSmoothAppearance()
        val backgroundRes = if (smoothEnabled) R.color.secondary else R.color.mute_inactive
        val textRes = if (smoothEnabled) R.color.on_secondary else R.color.on_mute_inactive

        binding.smoothButton.backgroundTintList = ColorStateList.valueOf(
            ContextCompat.getColor(this, backgroundRes)
        )
        binding.smoothButton.setTextColor(ContextCompat.getColor(this, textRes))
    }

    override fun onResume() {
        super.onResume()
        enterFullScreen()

        // The connection can end while this screen is in the background,
        // where there is no listener to hear it - the phone leaving the
        // building is the usual way. Coming back to a grid of faders that
        // look live but are attached to nothing is worse than being asked
        // to log in again, so check rather than assume.
        if (!MixerClient.isConnected) {
            returnToLogin()
            return
        }

        MixerClient.claimListener(this)
        AuxUsers.observe(auxUsersObserver)
        profileHeader.start()
        MixerClient.selectAux(auxIndex)
        MixerClient.requestBanks()

        // Loaded ahead of time, so the first tap in edit mode already has
        // the set to work on.
        if (MixerClient.personalizationAllowed) MixerClient.requestCustomBanks()
    }

    override fun onPause() {
        super.onPause()
        profileHeader.stop()
        MixerClient.releaseListener(this)
        AuxUsers.unobserve(auxUsersObserver)
    }

    // Hide the status/navigation bars so the mixer screen - where every
    // pixel matters for the fader grid - uses the whole display. A swipe
    // from the edge still reveals the bars briefly if the user needs them.
    private fun enterFullScreen() {
        WindowCompat.setDecorFitsSystemWindows(window, false)

        val controller = WindowInsetsControllerCompat(window, binding.root)
        controller.hide(WindowInsetsCompat.Type.systemBars())
        controller.systemBarsBehavior =
            WindowInsetsControllerCompat.BEHAVIOR_SHOW_TRANSIENT_BARS_BY_SWIPE
    }

    /**
     * Relabels one strip for this account only.
     *
     * Nothing here reaches the console: the server files the label
     * against the account and the snapshot live on the desk, and swaps
     * it into this connection's pushes. Which is why the dialog names
     * the snapshot - an account that works several shows gets a
     * different set of labels on each, and someone who renamed channel
     * 12 last week should be able to see that this one is separate.
     *
     * No optimistic update: the next levels push is 150ms away and
     * carries the new name, which is well inside what reads as
     * immediate - unlike a console rename, which has to travel to the
     * desk and back (see ChannelInputBottomSheet).
     */
    private fun showPersonalNameDialog(channel: ChannelState) {
        val field = EditText(this).apply {
            setText(channel.name)
            setSelection(text.length)
            inputType = InputType.TYPE_CLASS_TEXT or
                InputType.TYPE_TEXT_FLAG_CAP_CHARACTERS
            filters = arrayOf(InputFilter.LengthFilter(MAX_PERSONAL_NAME_LENGTH))
        }

        // AlertDialog gives a custom view no padding of its own.
        val padding = (resources.displayMetrics.density * 20).toInt()
        val frame = FrameLayout(this).apply {
            setPadding(padding, padding / 2, padding, 0)
            addView(field)
        }

        val snapshot = MixerClient.liveSnapshot
        val message = if (snapshot != null) {
            "Your name for this channel on \"$snapshot\". " +
                "Nobody else sees it, and the mixer is not changed."
        } else {
            "Your name for this channel. Nobody else sees it, " +
                "and the mixer is not changed."
        }

        AlertDialog.Builder(this)
            .setTitle("Rename for you only")
            .setMessage(message)
            .setView(frame)
            .setPositiveButton("Save") { _, _ ->
                MixerClient.setPersonalName(
                    channel.channel, field.text.toString().trim()
                )
            }
            // An empty name is how the server is asked to drop the
            // label, so this is a real action rather than a second
            // Cancel - it puts the console's own name back.
            .setNeutralButton("Reset") { _, _ ->
                MixerClient.setPersonalName(channel.channel, "")
            }
            .setNegativeButton("Cancel", null)
            .show()
    }

    private fun showPanSheet(channel: ChannelState) {
        val sheet = PanBottomSheet(
            this, channel.channel, channel.name, channel.pan ?: 0.0
        ) { ch, pan -> MixerClient.setPan(ch, pan) }

        sheet.setOnDismissListener {
            if (panSheet === sheet) panSheet = null
        }

        panSheet = sheet
        sheet.show()
    }

    private fun togglePresetsExpanded() {
        binding.presetsExpanded.visibility =
            if (binding.presetsExpanded.visibility == View.VISIBLE) View.GONE else View.VISIBLE
    }

    private fun showPresetSaveSheet() {
        val sheet = PresetSaveBottomSheet(this, currentAuxName()) { name ->
            MixerClient.savePreset(name)
        }

        sheet.setOnDismissListener {
            if (presetSaveSheet === sheet) presetSaveSheet = null
        }

        presetSaveSheet = sheet
        sheet.show()
    }

    private fun showPresetLoadSheet() {
        val sheet = PresetLoadBottomSheet(
            this,
            auxIndex,
            currentAuxName(),
            onLoad = { preset -> MixerClient.loadPreset(preset) },
            onManage = { preset -> showPresetManageSheet(preset) }
        )

        sheet.setOnDismissListener {
            if (presetLoadSheet === sheet) presetLoadSheet = null
        }

        presetLoadSheet = sheet
        sheet.show()

        // The sheet starts empty until this reply arrives (see onPresets),
        // rather than blocking show() on a round-trip to the server.
        MixerClient.requestPresets()
    }

    private fun switchAux(aux: AuxBus) {
        auxSheet?.state = BottomSheetBehavior.STATE_COLLAPSED

        if (aux.index == auxIndex) return

        // Pan/presets are per-aux-send, so sheets left open from the
        // previous aux would otherwise keep acting against the new one.
        dismissPanSheet()
        dismissPresetSheets()

        auxIndex = aux.index
        title = aux.name
        applyAuxWidth()
        showCurrentAux()
        MixerClient.selectAux(auxIndex)
    }

    // A mono aux has no pan axis, so the Pan button comes off the strip
    // entirely - the same thing the desktop does with its pan slider.
    // Unknown aux (an older server, or a rebuild before the list
    // arrives) is treated as stereo, which is how it always behaved.
    // Everything that names the aux currently being mixed: the bar along
    // the bottom of the strips, and the highlight in the drawer's list.
    // Called from the same places as applyAuxWidth so the two can never
    // describe different auxes.
    private fun setBanksExpanded(requested: Boolean) {
        // A tablet has the room to leave the banks out for good, so the
        // calls that fold the panel away after a pick do nothing there.
        val expanded = requested || isLargeScreen()

        // Edit mode lives in the panel; folding the panel away ends it.
        if (!expanded) setBankEditing(false)

        val panel = binding.bankPanel
        val alreadyThere = (panel.visibility == View.VISIBLE) == expanded

        // Nothing to do, and nothing to animate - this is also what makes
        // the collapse calls from onBanks and from picking a bank free
        // when the panel was never open.
        if (alreadyThere && bankPanelAnimator == null) return

        bankPanelAnimator?.cancel()

        // Points the way it will move, not at what it is.
        binding.bankToggle.animate()
            .rotation(if (expanded) 180f else 0f)
            .setDuration(BANK_PANEL_ANIM_MS)
            .start()
        binding.bankToggle.contentDescription =
            if (expanded) "Hide banks" else "Show banks"

        val from = if (panel.visibility == View.VISIBLE) panel.height else 0
        val to = if (expanded) measureBankPanelHeight(panel) else 0

        if (to == from) {
            finishBankPanel(panel, expanded)
            return
        }

        panel.visibility = View.VISIBLE

        bankPanelAnimator = ValueAnimator.ofInt(from, to).apply {
            duration = BANK_PANEL_ANIM_MS
            // Decelerating suits a panel being pulled down and released:
            // it arrives rather than stopping dead.
            interpolator = DecelerateInterpolator()

            addUpdateListener { anim ->
                panel.layoutParams.height = anim.animatedValue as Int
                panel.requestLayout()
            }

            addListener(object : AnimatorListenerAdapter() {
                override fun onAnimationEnd(animation: Animator) {
                    bankPanelAnimator = null
                    finishBankPanel(panel, expanded)
                }
            })

            start()
        }
    }

    /**
     * Hands the panel back to the layout once the animation is done: a
     * pinned pixel height would stop it growing if the bank list changed
     * under it.
     */
    private fun finishBankPanel(panel: View, expanded: Boolean) {
        panel.layoutParams.height = ViewGroup.LayoutParams.WRAP_CONTENT
        panel.visibility = if (expanded) View.VISIBLE else View.GONE
        panel.requestLayout()
    }

    /** How tall the panel wants to be, without showing it at that size first. */
    private fun measureBankPanelHeight(panel: View): Int {
        val available = (panel.parent as? View)?.width ?: return 0

        panel.measure(
            View.MeasureSpec.makeMeasureSpec(available, View.MeasureSpec.EXACTLY),
            View.MeasureSpec.makeMeasureSpec(0, View.MeasureSpec.UNSPECIFIED)
        )

        return panel.measuredHeight
    }

    /**
     * Brings the live mix into view before the sheet arrives at it.
     *
     * With a handful of auxes everything fits and this does nothing. On
     * a console with thirty, opening the sheet would otherwise land on
     * the top of the list with the mix you are actually on somewhere
     * below the fold - so the first thing you would do every time is
     * scroll to find it.
     */
    private fun scrollAuxListToSelection() {
        val manager = binding.auxSheetRecycler.layoutManager as? LinearLayoutManager ?: return
        val index = auxBuses.indexOfFirst { it.index == auxIndex }

        if (index < 0) return

        // One row above the selection where there is room, so it arrives
        // with some context rather than jammed against the top edge.
        manager.scrollToPositionWithOffset(maxOf(0, index - 1), 0)
    }

    private fun setAuxArrows(expanded: Boolean) {
        setAuxArrowRotation(if (expanded) 180f else 0f)
        binding.auxHandle.contentDescription =
            if (expanded) "Hide aux list" else "Show aux list"
    }

    private fun setAuxArrowRotation(degrees: Float) {
        binding.auxArrowStart.rotation = degrees
        binding.auxArrowEnd.rotation = degrees
    }

    private fun showCurrentAux() {
        binding.currentAuxLabel.text = title?.toString().orEmpty()
        auxAdapter?.selectedAux = auxIndex
    }

    private fun applyAuxWidth() {
        val aux = auxBuses.firstOrNull { it.index == auxIndex }
        adapter.panSupported = aux?.stereo ?: true

        if (aux?.stereo == false) {
            dismissPanSheet()
        }
    }

    private fun dismissPanSheet() {
        panSheet?.dismiss()
        panSheet = null
    }

    private fun currentAuxName(): String =
        auxBuses.firstOrNull { it.index == auxIndex }?.name ?: "Aux $auxIndex"

    private fun showPresetManageSheet(preset: Preset) {
        presetManageSheet?.dismiss()
        val sheet = PresetManageBottomSheet(this, preset)
        sheet.setOnDismissListener {
            if (presetManageSheet === sheet) presetManageSheet = null
        }
        presetManageSheet = sheet
        sheet.show()
    }

    private fun dismissPresetSheets() {
        presetManageSheet?.dismiss()
        presetManageSheet = null
        presetSaveSheet?.dismiss()
        presetSaveSheet = null
        presetLoadSheet?.dismiss()
        presetLoadSheet = null
    }

    private fun logout() {
        MixerClient.logout(SessionStore.getToken(this))
        SessionStore.clear(this)
        MixerClient.disconnect()
        returnToLogin()
    }

    private fun returnToLogin() {
        // A pan/preset sheet left showing would otherwise leak its window
        // once this activity is torn down by the task-clearing navigation
        // below.
        dismissPanSheet()
        dismissPresetSheets()
        bankChannelsSheet?.dismiss()
        bankChannelsSheet = null

        val intent = Intent(this, ConnectActivity::class.java)
        intent.flags = Intent.FLAG_ACTIVITY_NEW_TASK or Intent.FLAG_ACTIVITY_CLEAR_TASK
        startActivity(intent)
    }

    override fun onDisconnected() {
        binding.statusLabel.text = "Disconnected"
        returnToLogin()
    }

    // The socket actually dropped (network lost, server gone, ...) -
    // nothing to show here since we're navigating away regardless.
    override fun onConnectionFailed(message: String) {
        Toast.makeText(this, message, Toast.LENGTH_SHORT).show()
        returnToLogin()
    }

    // A protocol-level rejection (e.g. "not permitted for this aux") -
    // the connection itself is still fine, so just surface it in place.
    override fun onError(message: String) {
        binding.statusLabel.text = message
    }

    override fun onBanks(banks: List<String>) {
        // The answer to an edit that has since been overtaken by a newer
        // one still in flight - the grid already shows the newer set.
        if (pendingBankSaves > 0) return

        // No synthetic "All" entry: every channel at once is a whole
        // console's worth of strips, faders and meters for a phone that
        // can show a dozen - the same reason the desktop dropped its own
        // All button. The console's banks are the only choices.
        bankAdapter.submit(banks)

        if (banks.isEmpty()) {
            // A console that reports no banks at all: fall back to every
            // channel rather than leaving the operator with an empty
            // screen. A fallback, not a choice - there is still nothing
            // in the spinner to pick.
            if (selectedBank != null) {
                selectedBank = null
                bankAdapter.selectedBank = null
                MixerClient.selectBank(null)
            }

            // Kept open while editing: an empty grid with its "+" is
            // exactly where a first bank gets made.
            if (!bankEditing) setBanksExpanded(false)
            updateAddChannelTile()
            return
        }

        // Whatever was showing before a rebuild, else the console's own
        // first bank. Unlike the spinner this replaced, nothing selects
        // itself here - so the opening bank has to be asked for
        // explicitly rather than falling out of an adapter callback.
        val bank = selectedBank.takeIf { it in banks } ?: banks.first()

        if (bank != selectedBank) {
            selectedBank = bank
            MixerClient.selectBank(bank)
        }

        bankAdapter.selectedBank = bank
        updateAddChannelTile()
    }

    override fun onCustomBanks(banks: List<CustomBank>, channels: List<BankChannel>) {
        bankCatalog = channels

        if (pendingBankSaves > 0) pendingBankSaves--
        if (pendingBankSaves > 0) return

        customBanks = banks
        customBanksLoaded = true
        updateAddChannelTile()
    }

    // MARK: - Bank editing

    private fun setUpBankEditing() {
        val allowed = MixerClient.personalizationAllowed
        binding.bankEditRow.isVisible = allowed

        binding.bankEditButton.setOnClickListener { setBankEditing(!bankEditing) }
        binding.landscapeBankEditButton.setOnClickListener { setBankEditing(!bankEditing) }
        binding.addChannelTile.setOnClickListener { showBankChannelsSheet() }
        binding.landscapeAddChannelsButton.setOnClickListener { showBankChannelsSheet() }
        binding.bankRenameButton.setOnClickListener { askRenameBank() }
        binding.landscapeBankRenameButton.setOnClickListener { askRenameBank() }

        bankDrags = listOf(binding.bankRecycler, binding.landscapePanelRecycler).map { list ->
            ReorderDrag(
                list,
                count = { bankAdapter.bankCount },
                horizontalScroll = false,
                onLift = { bankAdapter.liftedPosition = it },
                onDrop = ::moveBank
            )
        }
        setUpBankTrash()

        channelDrag = ReorderDrag(
            binding.channelRecycler,
            count = { adapter.itemCount },
            horizontalScroll = true,
            onLift = { position ->
                adapter.liftedChannel = position?.let { adapter.channelAt(it)?.channel }
            },
            onDrop = ::moveChannel
        )

        // While editing, the strips are things to arrange rather than to
        // mix on: every touch is taken here before a fader or button can
        // see it. A swipe still scrolls the row, and a hold picks a strip up.
        val detector = GestureDetector(this, object : GestureDetector.SimpleOnGestureListener() {
            override fun onDown(e: MotionEvent) = true

            override fun onScroll(
                e1: MotionEvent?, e2: MotionEvent, distanceX: Float, distanceY: Float
            ): Boolean {
                binding.channelRecycler.scrollBy(distanceX.toInt(), 0)
                return true
            }

            override fun onFling(
                e1: MotionEvent?, e2: MotionEvent, velocityX: Float, velocityY: Float
            ): Boolean {
                binding.channelRecycler.fling(-velocityX.toInt(), 0)
                return true
            }

            override fun onLongPress(e: MotionEvent) {
                val list = binding.channelRecycler
                val child = list.findChildViewUnder(e.x, e.y) ?: return
                val position = list.getChildAdapterPosition(child)
                if (position != RecyclerView.NO_POSITION) channelDrag.start(child, position)
            }
        })

        binding.channelRecycler.addOnItemTouchListener(object : RecyclerView.OnItemTouchListener {
            override fun onInterceptTouchEvent(rv: RecyclerView, e: MotionEvent): Boolean {
                if (!bankEditing) return false
                if (e.actionMasked == MotionEvent.ACTION_DOWN) rv.stopScroll()
                detector.onTouchEvent(e)
                return true
            }

            override fun onTouchEvent(rv: RecyclerView, e: MotionEvent) {
                detector.onTouchEvent(e)
            }

            override fun onRequestDisallowInterceptTouchEvent(disallowIntercept: Boolean) {}
        })
    }

    private fun setBankEditing(on: Boolean) {
        if (on && !MixerClient.personalizationAllowed) return
        if (bankEditing == on) return

        bankEditing = on
        bankAdapter.editMode = on

        if (on) {
            MixerClient.requestCustomBanks()
        } else {
            bankChannelsSheet?.dismiss()
            bankChannelsSheet = null
        }

        listOf(
            binding.bankEditButton to binding.bankEditHint,
            binding.landscapeBankEditButton to binding.landscapeBankEditHint
        ).forEach { (button, hint) ->
            button.setImageResource(if (on) R.drawable.ic_check else R.drawable.ic_edit)
            button.background = if (on) {
                ContextCompat.getDrawable(this, R.drawable.edit_button_active)
            } else {
                borderlessBackground()
            }
            button.contentDescription = if (on) "Done editing banks" else "Edit banks"
            // A phone keeps the hint's room so the pencil does not jump;
            // a tablet has it beside the banks, where held room would
            // only squeeze them.
            hint.visibility = when {
                on -> View.VISIBLE
                isLargeScreen() -> View.GONE
                else -> View.INVISIBLE
            }
        }

        // Landscape's panel normally sits over a scrim that closes it on
        // a tap. While editing, the strips behind are part of the job.
        if (openPanel == Panel.BANK) binding.landscapeScrim.isVisible = !on

        updateAddChannelTile()
    }

    private fun borderlessBackground() = TypedValue().let { value ->
        theme.resolveAttribute(android.R.attr.selectableItemBackgroundBorderless, value, true)
        ContextCompat.getDrawable(this, value.resourceId)
    }

    private fun selectedCustomBank(): CustomBank? =
        customBanks.firstOrNull { it.name == selectedBank }

    private fun updateAddChannelTile() {
        val canAdd = bankEditing && selectedCustomBank() != null
        binding.addChannelTile.isVisible = canAdd
        binding.landscapeAddChannelsButton.isVisible = canAdd
        binding.bankRenameButton.isVisible = canAdd
        binding.landscapeBankRenameButton.isVisible = canAdd
        val canDelete = bankEditing && customBanks.isNotEmpty()
        binding.bankTrash.isVisible = canDelete
        binding.landscapeBankTrash.isVisible = canDelete
        // The button takes the hint's place (there is not room for both);
        // invisible rather than gone, so it still holds the tick at the end.
        binding.landscapeBankEditHint.visibility = when {
            canAdd -> View.INVISIBLE
            bankEditing -> View.VISIBLE
            else -> View.INVISIBLE
        }
    }

    private fun saveBanks(banks: List<CustomBank>) {
        customBanks = banks
        pendingBankSaves++
        MixerClient.saveCustomBanks(banks)
    }

    /**
     * The "+" bank: a "New bank" tile goes into the grid straight away
     * and the name is asked for. A bank with no name is not allowed, so
     * leaving the name empty (or cancelling) takes the tile away again
     * and nothing is saved.
     */
    private fun startNewBank() {
        if (!customBanksLoaded) {
            MixerClient.requestCustomBanks()
            Toast.makeText(this, "Loading your banks - try again", Toast.LENGTH_SHORT).show()
            return
        }

        if (customBanks.size >= MAX_CUSTOM_BANKS) {
            Toast.makeText(
                this, "That's the most banks you can have ($MAX_CUSTOM_BANKS)", Toast.LENGTH_SHORT
            ).show()
            return
        }

        bankAdapter.placeholder = true
        askNewBankName("")
    }

    private fun askNewBankName(initial: String) {
        showBankNameDialog(
            title = "New bank",
            confirm = "Create",
            initial = initial,
            onName = { name ->
                when {
                    name.isEmpty() -> bankAdapter.placeholder = false

                    customBanks.any { it.name.equals(name, ignoreCase = true) } -> {
                        // Asked again, the tile still waiting.
                        nameTakenToast(name)
                        askNewBankName(name)
                    }

                    else -> createBank(name)
                }
            },
            onCancel = { bankAdapter.placeholder = false }
        )
    }

    /** Renames the selected bank. An empty name, or the same one, leaves
     *  it as it was; another bank's name is refused and asked again. */
    private fun askRenameBank(initial: String? = null) {
        val bank = selectedCustomBank() ?: return

        showBankNameDialog(
            title = "Rename bank",
            confirm = "Save",
            initial = initial ?: bank.name,
            onName = { name ->
                when {
                    name.isEmpty() || name == bank.name -> {}

                    // Itself left out, so "drums" can become "Drums".
                    customBanks.any {
                        it.name != bank.name && it.name.equals(name, ignoreCase = true)
                    } -> {
                        nameTakenToast(name)
                        askRenameBank(name)
                    }

                    else -> renameBank(bank.name, name)
                }
            }
        )
    }

    private fun nameTakenToast(name: String) {
        Toast.makeText(this, "There is already a bank called \"$name\"", Toast.LENGTH_SHORT)
            .show()
    }

    /**
     * The name prompt both New and Rename use. [onName] gets the trimmed
     * text when the button (or the keyboard's Done) is pressed; [onCancel]
     * runs when the dialog goes away any other way.
     */
    private fun showBankNameDialog(
        title: String,
        confirm: String,
        initial: String,
        onName: (String) -> Unit,
        onCancel: () -> Unit = {}
    ) {
        val field = EditText(this).apply {
            setText(initial)
            setSelection(text.length)
            hint = "Bank name"
            inputType = InputType.TYPE_CLASS_TEXT or InputType.TYPE_TEXT_FLAG_CAP_WORDS
            filters = arrayOf(InputFilter.LengthFilter(MAX_BANK_NAME_LENGTH))
            isSingleLine = true
            imeOptions = android.view.inputmethod.EditorInfo.IME_ACTION_DONE
        }

        val padding = (resources.displayMetrics.density * 20).toInt()
        val frame = FrameLayout(this).apply {
            setPadding(padding, padding / 2, padding, 0)
            addView(field)
        }

        var confirmed = false

        val dialog = AlertDialog.Builder(this)
            .setTitle(title)
            .setView(frame)
            .setPositiveButton(confirm) { _, _ ->
                confirmed = true
                onName(field.text.toString().trim())
            }
            .setNegativeButton("Cancel", null)
            .setOnDismissListener { if (!confirmed) onCancel() }
            .create()

        // The keyboard's Done presses the button. Once only: Enter can
        // arrive here more than once for one press (a hardware key
        // reports its down and its up), and the dialog dismisses itself a
        // moment after the click rather than at once - so without this
        // the prompt opened twice over.
        var submitted = false
        field.setOnEditorActionListener { _, _, _ ->
            if (!submitted) {
                submitted = true
                dialog.getButton(AlertDialog.BUTTON_POSITIVE)?.performClick()
            }
            true
        }

        dialog.window?.setSoftInputMode(WindowManager.LayoutParams.SOFT_INPUT_STATE_VISIBLE)
        dialog.show()
        field.requestFocus()
    }

    /** In place, so the bank keeps its spot in the grid, and stays the
     *  one on screen under its new name. */
    private fun renameBank(from: String, to: String) {
        val updated = customBanks.map { if (it.name == from) CustomBank(to, it.channels) else it }
        saveBanks(updated)
        bankAdapter.submit(updated.map { it.name })

        // Asked for after the save: the server drops a selection whose
        // name has just gone, so the new name is picked again here.
        selectedBank = to
        bankAdapter.selectedBank = to
        MixerClient.selectBank(to)
        updateAddChannelTile()
    }

    private fun createBank(name: String) {
        val updated = customBanks + CustomBank(name, emptyList())
        saveBanks(updated)

        bankAdapter.placeholder = false
        bankAdapter.submit(updated.map { it.name })

        // Straight onto the new bank, so the "+" channel beside the
        // strips is the obvious next tap.
        selectedBank = name
        bankAdapter.selectedBank = name
        MixerClient.selectBank(name)
        updateAddChannelTile()
    }

    /**
     * The bin beside Rename in edit mode: a bank dragged onto it is
     * deleted, once confirmed. It lights up while a bank is over it.
     * Only bank drags count - a strip dragged over it is not taken.
     */
    private fun setUpBankTrash() {
        listOf(binding.bankTrash, binding.landscapeBankTrash).forEach { bin ->
            bin.setOnClickListener {
                Toast.makeText(this, "Drag a bank onto the bin to delete it", Toast.LENGTH_SHORT)
                    .show()
            }

            bin.setOnDragListener { _, event ->
                val drag = bankDrags.firstOrNull { it === event.localState }
                    ?: return@setOnDragListener false

                when (event.action) {
                    DragEvent.ACTION_DRAG_ENTERED -> setBinLit(bin, true)
                    DragEvent.ACTION_DRAG_EXITED, DragEvent.ACTION_DRAG_ENDED -> setBinLit(bin, false)
                    DragEvent.ACTION_DROP -> {
                        setBinLit(bin, false)
                        drag.draggingPosition?.let(::askDeleteBank)
                    }
                }
                true
            }
        }
    }

    private fun setBinLit(bin: ImageButton, lit: Boolean) {
        bin.background = if (lit) {
            ContextCompat.getDrawable(this, R.drawable.trash_drop_active)
        } else {
            borderlessBackground()
        }
        if (lit) {
            bin.setColorFilter(ContextCompat.getColor(this, R.color.on_primary))
        } else {
            bin.clearColorFilter()
        }
        if (lit) bin.performHapticFeedback(HapticFeedbackConstants.CLOCK_TICK)
    }

    private fun askDeleteBank(position: Int) {
        val name = customBanks.getOrNull(position)?.name ?: return

        AlertDialog.Builder(this)
            .setTitle("Delete \"$name\"?")
            .setMessage("Only the bank goes - the channels in it and their mix are not touched.")
            .setNegativeButton("Cancel", null)
            .setPositiveButton("Delete") { _, _ -> deleteBank(name) }
            .show()
    }

    /** Takes the bank out of the list; if it was the one on screen, the
     *  first bank left takes its place (or none, when it was the last). */
    private fun deleteBank(name: String) {
        val updated = customBanks.filterNot { it.name == name }
        if (updated.size == customBanks.size) return

        saveBanks(updated)
        bankAdapter.submit(updated.map { it.name })

        if (selectedBank == name) {
            val next = updated.firstOrNull()?.name
            selectedBank = next
            bankAdapter.selectedBank = next
            MixerClient.selectBank(next)
        }
        updateAddChannelTile()
    }

    private fun moveBank(from: Int, to: Int) {
        if (from !in customBanks.indices) return

        val updated = customBanks.toMutableList()
        val moving = updated.removeAt(from)
        updated.add(if (to > from) to - 1 else to, moving)

        saveBanks(updated)
        bankAdapter.submit(updated.map { it.name })
    }

    private fun moveChannel(from: Int, to: Int) {
        val bank = selectedCustomBank() ?: return
        val moving = adapter.channelAt(from)?.channel ?: return
        // Null when it goes after the last strip.
        val before = adapter.channelAt(to)?.channel

        val order = bank.channels.toMutableList()
        if (!order.remove(moving)) return

        val at = before?.let { order.indexOf(it) }?.takeIf { it >= 0 } ?: order.size
        order.add(at, moving)

        adapter.reorder(order)
        saveBanks(customBanks.map { if (it.name == bank.name) CustomBank(it.name, order) else it })
    }

    private fun showBankChannelsSheet() {
        val bank = selectedCustomBank() ?: return

        if (bankCatalog.isEmpty()) {
            MixerClient.requestCustomBanks()
            Toast.makeText(this, "Loading channels - try again", Toast.LENGTH_SHORT).show()
            return
        }

        bankChannelsSheet?.dismiss()

        val sheet = BankChannelsBottomSheet(
            this, bank.name, bankCatalog, bank.channels
        ) { channel, checked -> toggleBankChannel(bank.name, channel, checked) }

        sheet.setOnDismissListener {
            if (bankChannelsSheet === sheet) bankChannelsSheet = null
        }

        bankChannelsSheet = sheet
        sheet.show()
    }

    /** A tick adds the channel at the end of the bank; an untick takes
     *  it out wherever it was. Order is the drag's job. */
    private fun toggleBankChannel(bankName: String, channel: Int, checked: Boolean) {
        val updated = customBanks.map { bank ->
            when {
                bank.name != bankName -> bank
                checked && channel !in bank.channels -> CustomBank(bank.name, bank.channels + channel)
                !checked -> CustomBank(bank.name, bank.channels - channel)
                else -> bank
            }
        }

        if (updated != customBanks) saveBanks(updated)
    }

    override fun onLevels(aux: Int, channels: List<ChannelState>) {
        if (chromeVisible) binding.snapshotBar.root.showSnapshot(MixerClient.liveSnapshot)
        if (aux != auxIndex) return
        adapter.updateChannels(channels, draggingChannels, dragReleasedAt)

        panSheet?.let { sheet ->
            channels.firstOrNull { it.channel == sheet.channel }?.pan?.let(sheet::updateIfIdle)
        }
    }

    override fun onPresets(presets: List<Preset>) {
        presetLoadSheet?.setPresets(presets)
        presetManageSheet?.let { sheet ->
            sheet.update(presets.firstOrNull { it.id == sheet.presetId })
        }
    }

    override fun onShareTargets(users: List<String>, names: Map<String, String>) {
        presetManageSheet?.setShareTargets(users, names)
    }

    override fun onPresetSaved(name: String) {
        presetSaveSheet?.dismiss()
        presetSaveSheet = null
        Toast.makeText(this, "Saved preset \"$name\"", Toast.LENGTH_SHORT).show()
    }

    override fun onPresetLoaded(name: String) {
        presetLoadSheet?.dismiss()
        presetLoadSheet = null
        Toast.makeText(this, "Loaded preset \"$name\"", Toast.LENGTH_SHORT).show()
    }
}
