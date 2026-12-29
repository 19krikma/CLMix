package com.clmix

import android.content.Context
import android.os.Handler
import android.os.Looper
import okhttp3.OkHttpClient
import okhttp3.Request
import okhttp3.Response
import okhttp3.WebSocket
import okhttp3.WebSocketListener
import org.json.JSONArray
import org.json.JSONObject
import java.util.concurrent.TimeUnit

interface MixerClientListener {
    fun onConnected() {}
    fun onDisconnected() {}

    // The socket itself never opened/dropped (host unreachable, refused,
    // timed out, ...) - distinct from onError, which is a normal protocol
    // reply from a server we *did* reach telling us a specific request
    // was rejected (wrong permission, bad snapshot, ...).
    fun onConnectionFailed(message: String) {}

    fun onError(message: String) {}

    // token is set whenever ok is true (both a fresh username/password
    // login and a resumed one) - see SessionStore for what callers should
    // do with it. Null when ok is false.
    fun onLoginResult(ok: Boolean, message: String?, token: String? = null) {}
    fun onAuxes(auxes: List<AuxBus>) {}

    // Arrives ~20x a second while a mix is moving, carrying one row per
    // visible channel. sequence advances per frame so views can tell a
    // fresh sample from a redraw of the same one - the meter ballistics
    // depend on that distinction (see ChannelMeterView).
    fun onMeters(sequence: Long, meters: Map<Int, MeterLevels>) {}
    fun onBanks(banks: List<String>) {}
    /** The surface layout, layer by layer - Mixer Control only, and only
     *  from a server new enough to send it. Arrives just before onBanks. */
    fun onBankLayers(layers: List<BankLayer>) {}
    fun onLevels(aux: Int, channels: List<ChannelState>) {}
    fun onPresets(presets: List<Preset>) {}

    /** The accounts this one can share a preset with. */
    /** names maps username to "First Last"; missing where unset. */
    fun onShareTargets(users: List<String>, names: Map<String, String>) {}
    fun onPresetSaved(name: String) {}
    fun onPresetLoaded(name: String) {}

    /** This account's own banks, with the console's full channel list
     *  to pick from. Both arrive together because the editor needs both
     *  and neither is worth a round trip of its own. */
    fun onCustomBanks(banks: List<CustomBank>, channels: List<BankChannel>) {}

    /** The open EQ screen's channel, on the levels cadence, for as long
     *  as selectEq() has one selected. */
    fun onEq(eq: ChannelEq) {}

    /** The open Dynamics screen's channel, on the levels cadence. */
    fun onDynamics(dynamics: ChannelDynamics) {}
}

/**
 * Talks to the CLMix desktop app's RemoteServer
 * (services/remote_server.py) over a WebSocket, using the same JSON
 * protocol: login/logout/list_auxes/list_banks/select_aux/select_mixer/
 * select_bank/select_eq/select_dyn/leave_aux/
 * set_level/set_pan/set_mute/set_eq/set_dyn/set_personal_name/
 * list_presets/save_preset/load_preset out,
 * login_result/auxes/banks/levels/eq/dynamics/presets/preset_saved/
 * preset_loaded/sync/aux_users/
 * error in.
 *
 * The server rejects every action until a successful "login" - callers
 * must send credentials via login() (or a saved token via
 * loginWithToken()) and wait for onLoginResult(true) before calling
 * requestAuxes() or anything else.
 */
object MixerClient {
    private val httpClient = OkHttpClient.Builder()
        .pingInterval(15, TimeUnit.SECONDS)
        .build()

    private val mainHandler = Handler(Looper.getMainLooper())

    private var webSocket: WebSocket? = null
    private var appContext: Context? = null

    // True while the demo console is standing in for a real server. It
    // is checked in exactly three places - connect, disconnect and send
    // - because the demo answers on the wire protocol rather than at
    // this object's API: every reply it makes goes through
    // handleMessage and the ordinary parse, permission and dispatch
    // path, so nothing else in the app has to know it is on.
    //
    // REMOVE WITH DEMO MODE.
    private var demoMode = false

    // Screens claim this on resume and release it on pause. It is a
    // stack rather than a single slot because a configuration change
    // rebuilds every activity in the task, and the ones sitting
    // in the back stack each run onResume as they relaunch, in an order
    // Android does not guarantee. With one slot, whichever background
    // screen happened to resume last captured the push stream: pushes
    // went to ConnectActivity, which ignores them, and the mixer grid sat
    // empty until the connection was rebuilt. Releasing removes only that
    // claimant, so the foreground screen's claim is still underneath and
    // takes over again the moment the transient one lets go.
    private val listeners = mutableListOf<MixerClientListener>()

    val listener: MixerClientListener?
        get() = listeners.lastOrNull()

    fun claimListener(listener: MixerClientListener) {
        listeners.remove(listener)
        listeners.add(listener)
    }

    fun releaseListener(listener: MixerClientListener) {
        listeners.remove(listener)
    }
    var isConnected: Boolean = false
        private set

    // Set from login_result - gates whether MixerActivity shows the
    // Presets UI at all, mirroring the server's own per-user permission
    // check (which still applies regardless of what the client shows).
    var presetsAllowed: Boolean = false
        private set

    // Set from login_result - gates whether the Mute button is offered,
    // mirroring the server's own per-user check (which still applies
    // regardless of what the client shows). Defaults true: an account
    // with no explicit setting, and an older server that never sends the
    // field, both mean "allowed".
    var muteAllowed: Boolean = true
        private set

    // Set from login_result - whether this account may take the console's
    // own channel faders, mutes and pans (the main mix) rather than one
    // performer's sends. Gates the choice offered right after login; the
    // server checks it again on every write regardless. Defaults false,
    // which is also what an older server that never sends the field
    // means.
    var mixerControlAllowed: Boolean = false
        private set

    // Set from login_result - whether this account may give channels its
    // own labels on the aux screens. Purely a display thing: the server
    // files the label against the account and swaps it into this
    // connection's pushes, and nothing about it reaches the console or
    // any other account. Defaults false, which is also what an older
    // server that never sends the field means.
    var personalizationAllowed: Boolean = false
        private set

    // The snapshot live on the console right now, from the levels frames
    // - not the account's snapshot *scope*, which may be "All Snapshots".
    // A personal rename is filed against this, so the rename dialog can
    // name the show the label will belong to. Null until the first frame,
    // or against a server too old to send it.
    var liveSnapshot: String? = null
        private set

    // Mixer Control's desk bank fader by fader - a strip id, or null for
    // an empty fader - from the latest levels frame. Null when the frame
    // carries none (an older server, or no desk bank). See withGaps.
    var bankSlots: List<Int?>? = null
        private set

    // Set from login_result - the range each head-amp dial sweeps, in dB,
    // as the desktop reads it off the console's own parameter table. Held
    // here rather than compiled into the sheet so a corrected range ships
    // with the desktop instead of waiting on a store release; the defaults
    // are the same values and are what an older server that never sends
    // the field leaves in place.
    var gainRange: ClosedFloatingPointRange<Double> = HEAD_AMP_GAIN_RANGE
        private set

    var trimRange: ClosedFloatingPointRange<Double> = HEAD_AMP_TRIM_RANGE
        private set

    // Advances once per received meter frame. The server only sends a
    // frame when something actually changed, so a bar that stops being
    // fed stops being pushed back up and releases away, exactly as on
    // the desk.
    private var meterSequence: Long = 0

    // The one protocol error callers treat specially rather than just
    // displaying: the account is scoped to a different snapshot than the
    // one currently live on the console, which is a standing permissions
    // problem rather than anything retrying will fix. Exposed as a
    // constant so ConnectActivity can recognize it without re-hardcoding
    // the wording that friendlyServerMessage below produces.
    const val SNAPSHOT_DENIED =
        "Access denied: not permitted for the current snapshot"

    // What the "aux" field of a levels frame carries in mixer mode: no
    // bus is being ridden, and the server sends a value no real aux index
    // could collide with rather than dropping the field the aux screens
    // already parse.
    const val MIXER_AUX = -1

    // Called once from CLMixApplication.onCreate() - gives this singleton
    // an application Context (never an Activity one, to avoid leaking it)
    // so it can start/stop MixerConnectionService itself.
    fun init(context: Context) {
        appContext = context.applicationContext
    }

    fun connect(host: String, port: Int) {
        disconnect()

        // REMOVE WITH DEMO MODE. No socket, and deliberately no
        // foreground service either: that exists to keep a *live* socket
        // alive through a screen lock, and there is nothing here for it
        // to protect.
        if (host == DemoMixer.HOST) {
            demoMode = true
            isConnected = true
            DemoMixer.start()
            onMain { listener?.onConnected() }
            return
        }

        val request = Request.Builder()
            .url("ws://$host:$port")
            .build()

        webSocket = httpClient.newWebSocket(request, object : WebSocketListener() {
            override fun onOpen(webSocket: WebSocket, response: Response) {
                // A socket given up on before its handshake finished - the
                // connect screen's Cancel, or a newer connect() - is not
                // let come back to life here.
                if (webSocket !== this@MixerClient.webSocket) {
                    webSocket.cancel()
                    return
                }
                isConnected = true

                // Started here rather than in connect(): the service
                // exists to keep a *live* socket alive, so starting it
                // for an attempt that may never connect only creates a
                // notification to immediately withdraw - and a start/stop
                // race with it. An unreachable server now never starts
                // one at all.
                appContext?.let(MixerConnectionService::start)

                onMain { listener?.onConnected() }
            }

            override fun onMessage(webSocket: WebSocket, text: String) {
                // Late frames from a socket already let go of (a reply
                // that was in flight when Cancel was tapped) are dropped.
                if (webSocket !== this@MixerClient.webSocket) return
                handleMessage(text)
            }

            override fun onFailure(webSocket: WebSocket, t: Throwable, response: Response?) {
                if (!releaseIfCurrent(webSocket)) return
                onMain { listener?.onConnectionFailed("Server unreachable") }
            }

            override fun onClosed(webSocket: WebSocket, code: Int, reason: String) {
                if (!releaseIfCurrent(webSocket)) return
                onMain { listener?.onDisconnected() }
            }
        })
    }

    fun disconnect() {
        // The next connection may be another account, or another desk.
        Chat.clear()
        Profile.clear()
        AuxUsers.clear()

        // REMOVE WITH DEMO MODE. Leaving the demo is the same act as
        // closing a socket, so it runs the same teardown and reports
        // itself the same way - the real path's onDisconnected arrives
        // from the socket's own close callback, which there is none of
        // here.
        if (demoMode) {
            demoMode = false
            DemoMixer.stop()
            releaseConnection()
            onMain { listener?.onDisconnected() }
            return
        }

        // Still handshaking: there is nobody to say goodbye to yet, and
        // close() would wait out the connect rather than stop it.
        if (isConnected) webSocket?.close(1000, "bye") else webSocket?.cancel()
        releaseConnection()
    }

    /**
     * Tears down after a socket ends on its own - a server that stopped,
     * or a phone that walked out of range of it.
     *
     * Returns false, having done nothing, when the callback belongs to a
     * socket that is no longer the current one: connect() closes the
     * previous socket before opening a new one, and the old socket's
     * callbacks can land afterwards. Without this check that late
     * callback would tear down the connection that just replaced it.
     */
    @Synchronized
    private fun releaseIfCurrent(socket: WebSocket): Boolean {
        if (socket !== webSocket) return false

        releaseConnection()
        return true
    }

    /**
     * Drops every trace of a live connection, foreground service included.
     *
     * Stopping the service is the point: it is what keeps the process
     * alive and exempt from background throttling while a socket is up,
     * so leaving it running after the socket is gone means the app sits
     * in the notification shade burning battery for a server that is no
     * longer there - which is exactly what happened when someone left
     * the building with the app still open.
     */
    private fun releaseConnection() {
        webSocket = null
        isConnected = false
        presetsAllowed = false
        muteAllowed = true
        mixerControlAllowed = false
        personalizationAllowed = false
        liveSnapshot = null
        onMain { SosAlerts.reset() }
        gainRange = HEAD_AMP_GAIN_RANGE
        trimRange = HEAD_AMP_TRIM_RANGE
        appContext?.let(MixerConnectionService::stop)
        onMain {
            ServerSync.reset()
            AuxUsers.clear()
        }
    }

    /**
     * Folds in the head-amp ranges from login_result, if the server sent
     * any. A malformed or inverted pair is ignored rather than applied -
     * a dial whose min exceeds its max cannot be turned at all, and the
     * built-in defaults are correct for every console seen so far.
     */
    private fun readHeadAmpRanges(headAmp: JSONObject?) {
        gainRange = readRange(headAmp, "gain") ?: HEAD_AMP_GAIN_RANGE
        trimRange = readRange(headAmp, "trim") ?: HEAD_AMP_TRIM_RANGE
    }

    private fun readRange(
        headAmp: JSONObject?,
        key: String
    ): ClosedFloatingPointRange<Double>? {
        val pair = headAmp?.optJSONArray(key) ?: return null

        if (pair.length() < 2) return null

        val low = pair.optDoubleOrNull(0) ?: return null
        val high = pair.optDoubleOrNull(1) ?: return null

        return if (low < high) low..high else null
    }

    fun login(username: String, password: String) = send(
        JSONObject()
            .put("action", "login")
            .put("username", username)
            .put("password", password)
            .put("features", features())
    )

    // Resumes a previously-issued session (see SessionStore) instead of
    // sending the password again - the server replies with the same
    // login_result shape either way (RemoteServer._handle_token_login).
    fun loginWithToken(token: String) = send(
        JSONObject()
            .put("action", "login")
            .put("token", token)
            .put("features", features())
    )

    // What this app understands beyond the original protocol, sent with
    // every login so the server can tell it from an older one. "sync":
    // it handles the desktop's resync - see ServerSync.
    private fun features() = JSONArray().put("sync")

    // Explicit logout: revokes the token server-side (RemoteServer pops it
    // from _sessions) before the socket closes, so a copy of the token
    // sitting on disk elsewhere can no longer resume this account.
    fun logout(token: String?) {
        if (token != null) {
            send(JSONObject().put("action", "logout").put("token", token))
        }
    }

    fun requestAuxes() = send(JSONObject().put("action", "list_auxes"))

    private fun parseBankLayers(arr: JSONArray): List<BankLayer> =
        (0 until arr.length()).mapNotNull { i ->
            val layer = arr.optJSONObject(i) ?: return@mapNotNull null
            val banks = layer.optJSONArray("banks") ?: JSONArray()
            BankLayer(
                layer.optInt("layer", i + 1),
                (0 until banks.length()).mapNotNull { j ->
                    val bank = banks.optJSONObject(j) ?: return@mapNotNull null
                    LayoutBank(
                        bank.optString("id"),
                        bank.optString("name"),
                        bank.optInt("inputs")
                    )
                }
            )
        }

    fun requestBanks() = send(JSONObject().put("action", "list_banks"))

    fun selectAux(aux: Int) =
        send(JSONObject().put("action", "select_aux").put("aux", aux))

    /**
     * Tells the server this phone is back on its aux list and riding
     * nothing, so it drops out of that aux's active users. Only sent to
     * a server that reports active users at all: an older one would
     * answer an action it does not know with an error.
     */
    fun leaveAux() {
        if (AuxUsers.supported) send(JSONObject().put("action", "leave_aux"))
    }

    // Switches this socket to full mixer control: from here on the
    // level/pan/mute actions below ride the console's own channel fader,
    // panner and mute instead of an aux's sends. selectAux() switches it
    // back. Refused unless the account holds the permission.
    fun selectMixerControl() = send(JSONObject().put("action", "select_mixer"))

    fun selectBank(bank: String?) {
        val msg = JSONObject().put("action", "select_bank")
        msg.put("bank", bank ?: JSONObject.NULL)
        send(msg)
    }

    fun setLevel(channel: Int, level: Double) = send(
        JSONObject()
            .put("action", "set_level")
            .put("channel", channel)
            .put("level", level)
    )

    fun setPan(channel: Int, pan: Double) = send(
        JSONObject()
            .put("action", "set_pan")
            .put("channel", channel)
            .put("pan", pan)
    )

    // In aux mode this mutes the channel in the selected mix only (the
    // server writes the console's per-send on/off flag). In mixer mode it
    // writes the console's own channel mute.
    fun setMute(channel: Int, muted: Boolean) = send(
        JSONObject()
            .put("action", "set_mute")
            .put("channel", channel)
            .put("muted", muted)
    )

    // A bus's hard mute - the master, a group, an aux or a matrix. Mixer
    // mode only, like the rest of a bus's processing.
    fun setHardMute(channel: Int, muted: Boolean) = send(
        JSONObject()
            .put("action", "set_hard_mute")
            .put("channel", channel)
            .put("muted", muted)
    )

    // The channel's own input stage. Mixer mode only: a head amp feeds
    // every mix and the recording at once, so the server refuses these
    // outright on an aux socket.
    fun setGain(channel: Int, gain: Double) = send(
        JSONObject()
            .put("action", "set_gain")
            .put("channel", channel)
            .put("gain", gain)
    )

    fun setTrim(channel: Int, trim: Double) = send(
        JSONObject()
            .put("action", "set_trim")
            .put("channel", channel)
            .put("trim", trim)
    )

    fun setPhantom(channel: Int, phantom: Boolean) = send(
        JSONObject()
            .put("action", "set_phantom")
            .put("channel", channel)
            .put("phantom", phantom)
    )

    // The alternate input's own head amp. Trim has no alt twin - setTrim
    // covers whichever input is live.
    fun setAltGain(channel: Int, gain: Double) = send(
        JSONObject()
            .put("action", "set_alt_gain")
            .put("channel", channel)
            .put("gain", gain)
    )

    fun setAltPhantom(channel: Int, phantom: Boolean) = send(
        JSONObject()
            .put("action", "set_alt_phantom")
            .put("channel", channel)
            .put("phantom", phantom)
    )

    /** Switches the channel between its main (false) and alt (true) input. */
    /** Channel delay time in ms - the server puts it on the wire in seconds. */
    fun setDelay(channel: Int, delayMs: Double) = send(
        JSONObject()
            .put("action", "set_delay")
            .put("channel", channel)
            .put("delay_ms", delayMs)
    )

    /**
     * One setting of an insert point: slot "A" or "B"; param "in",
     * "phantom" or "pad" with a Boolean, or "gain" with dB.
     */
    fun setInsert(channel: Int, slot: String, param: String, value: Any) = send(
        JSONObject()
            .put("action", "set_insert")
            .put("channel", channel)
            .put("slot", slot)
            .put("param", param)
            .put("value", value)
    )

    fun setDelayOn(channel: Int, on: Boolean) = send(
        JSONObject()
            .put("action", "set_delay_on")
            .put("channel", channel)
            .put("delay_on", on)
    )

    /** Fine delay in samples, -127..127. */
    fun setFineDelay(channel: Int, samples: Int) = send(
        JSONObject()
            .put("action", "set_fine_delay")
            .put("channel", channel)
            .put("fine_delay", samples)
    )

    fun setAltIn(channel: Int, altIn: Boolean) = send(
        JSONObject()
            .put("action", "set_alt_in")
            .put("channel", channel)
            .put("alt_in", altIn)
    )

    // phase is the console's own enum, not a flag - 0 normal, 1..3 the
    // inverted states a stereo channel has (see ChannelState.phase). The
    // number is sent so a state the desk already holds is written back
    // unchanged rather than collapsed to 1.
    fun setPhase(channel: Int, phase: Int) = send(
        JSONObject()
            .put("action", "set_phase")
            .put("channel", channel)
            .put("phase", phase)
    )

    /**
     * Opens (or, with null, closes) one channel's EQ: from here on the
     * server follows each levels push with an "eq" frame for it. Mixer
     * mode only, like everything else that reaches the channel itself.
     */
    fun selectEq(channel: Int?) = send(
        JSONObject()
            .put("action", "select_eq")
            .put("channel", channel ?: JSONObject.NULL)
    )

    /** EQ in/out for the whole section. */
    fun setEqIn(channel: Int, isIn: Boolean) = sendEq(channel, "eq_in", null, isIn)

    fun setEqBandOn(channel: Int, band: Int, on: Boolean) =
        sendEq(channel, "band_on", band, on)

    fun setEqFreq(channel: Int, band: Int, hz: Double) = sendEq(channel, "freq", band, hz)

    fun setEqGain(channel: Int, band: Int, db: Double) = sendEq(channel, "gain", band, db)

    fun setEqQ(channel: Int, band: Int, q: Double) = sendEq(channel, "q", band, q)

    /** lo is the high-pass (it cuts the lows), hi the low-pass. */
    fun setFilterIn(channel: Int, lo: Boolean, isIn: Boolean) =
        sendEq(channel, if (lo) "lo_filter_in" else "hi_filter_in", null, isIn)

    fun setFilterFreq(channel: Int, lo: Boolean, hz: Double) =
        sendEq(channel, if (lo) "lo_filter_freq" else "hi_filter_freq", null, hz)

    private fun sendEq(channel: Int, param: String, band: Int?, value: Any) {
        val msg = JSONObject()
            .put("action", "set_eq")
            .put("channel", channel)
            .put("param", param)
            .put("value", value)

        if (band != null) msg.put("band", band)
        send(msg)
    }

    /** Opens (or, with null, closes) one channel's Dynamics screen - the
     *  same arrangement as selectEq, for a "dynamics" frame. */
    fun selectDynamics(channel: Int?) = send(
        JSONObject()
            .put("action", "select_dyn")
            .put("channel", channel ?: JSONObject.NULL)
    )

    fun setCompIn(channel: Int, isIn: Boolean) = sendDyn(channel, "comp_in", isIn)

    fun setGateIn(channel: Int, isIn: Boolean) = sendDyn(channel, "gate_in", isIn)

    /** One multiband band (1..3) in or out. */
    fun setBandIn(channel: Int, band: Int, isIn: Boolean) =
        sendDyn(channel, "comp_band_in_$band", isIn)

    fun setDynamics(channel: Int, param: DynParam, value: Double) =
        sendDyn(channel, param.wireName, value)

    private fun sendDyn(channel: Int, param: String, value: Any) = send(
        JSONObject()
            .put("action", "set_dyn")
            .put("channel", channel)
            .put("param", param)
            .put("value", value)
    )

    // Renames the channel on the console itself - every surface and every
    // other phone sees it. The server trims and caps the text.
    fun setName(channel: Int, name: String) = send(
        JSONObject()
            .put("action", "set_name")
            .put("channel", channel)
            .put("name", name)
    )

    // The opposite of setName above, despite the likeness: this one
    // changes nothing on the console. The label is stored against this
    // account and the snapshot currently live on the desk, and swapped
    // into this connection's own pushes - no other phone, and no surface
    // on the desk, ever sees it. An empty name clears the label and puts
    // the console's own name back. Aux screens only; the server refuses
    // it from a socket in mixer mode.
    fun setPersonalName(channel: Int, name: String) = send(
        JSONObject()
            .put("action", "set_personal_name")
            .put("channel", channel)
            .put("name", name)
    )

    /**
     * This account's own banks and the channel list to build them from.
     * Behind the personalization permission, like personal names and for
     * the same reason: it is this account's view of a console everyone
     * else is sharing, and nothing it writes reaches the desk.
     */
    fun requestCustomBanks() = send(JSONObject().put("action", "list_custom_banks"))

    /**
     * Replaces the whole set. Whole set rather than one bank at a time
     * because add, remove, rename and re-checking a bank's channels are
     * then the same write, and the order sent is the order the picker
     * shows.
     */
    fun saveCustomBanks(banks: List<CustomBank>) {
        val array = JSONArray()

        for (bank in banks) {
            array.put(
                JSONObject()
                    .put("name", bank.name)
                    .put("channels", JSONArray(bank.channels))
            )
        }

        send(JSONObject().put("action", "save_custom_banks").put("banks", array))
    }

    // any_aux: list every preset this account can see, not just this
    // aux's - the Load sheet warns before loading across auxes.
    /** An SOS to the sound engineer - see Sos. reason is the id of one
     *  of the options the server sent. */
    fun sendSos(reason: String) = send(
        JSONObject().put("action", "sos").put("reason", reason)
    )

    /** A sound tech clearing an SOS - for every phone and the desktop. */
    fun clearSos(id: Int) = send(
        JSONObject().put("action", "sos_clear").put("id", id)
    )

    /** This account's own profile - answered with "profile". */
    fun requestProfile() = send(JSONObject().put("action", "get_profile"))

    /**
     * Edits this account. Null leaves a field alone; username and
     * newPassword also need currentPassword. Answered with
     * "profile_result" and, when it worked, a fresh "profile".
     */
    fun updateProfile(
        firstName: String?,
        lastName: String?,
        username: String?,
        newPassword: String?,
        currentPassword: String?,
    ) {
        val msg = JSONObject().put("action", "update_profile")
        firstName?.let { msg.put("first_name", it) }
        lastName?.let { msg.put("last_name", it) }
        username?.let { msg.put("username", it) }
        newPassword?.let { msg.put("new_password", it) }
        currentPassword?.let { msg.put("current_password", it) }
        send(msg)
    }

    /** A Leader's badge colour, "#RRGGBB" - answered like any profile edit. */
    fun setLeaderColor(color: String) = send(
        JSONObject().put("action", "update_profile").put("leader_color", color)
    )

    /** Chat senders' pictures - each answered with a "picture". */
    fun requestPictures(users: List<String>) = send(
        JSONObject().put("action", "get_pictures").put("users", JSONArray(users))
    )

    /** A base64 JPEG for this account's picture, or null to remove it. */
    fun setProfilePicture(picture: String?) = send(
        JSONObject().put("action", "set_profile_picture")
            .put("picture", picture ?: JSONObject.NULL)
    )

    /** The shared chat so far - answered with "chat_history". See Chat. */
    fun requestChatHistory() = send(JSONObject().put("action", "chat_history"))

    /** A message to everyone; it comes back as "chat" like anyone's. */
    fun sendChat(text: String) = send(
        JSONObject().put("action", "chat_send").put("text", text)
    )

    fun requestPresets() = send(
        JSONObject().put("action", "list_presets").put("any_aux", true)
    )

    fun savePreset(name: String) = send(
        JSONObject()
            .put("action", "save_preset")
            .put("name", name)
    )

    // By id where the server gave one; by name on a server from before
    // owners, which never did.
    fun loadPreset(preset: Preset) = send(
        JSONObject()
            .put("action", "load_preset")
            // Already confirmed by the user when the aux differs.
            .put("any_aux", true)
            .apply {
                if (preset.id.isEmpty()) put("name", preset.name) else put("id", preset.id)
            }
    )

    // The owner's alone - the server answers each with a fresh presets
    // list, which is what updates the sheets.
    fun deletePreset(id: String) = send(
        JSONObject().put("action", "delete_preset").put("id", id)
    )

    fun setPresetPublic(id: String, public: Boolean) = send(
        JSONObject().put("action", "set_preset_public").put("id", id).put("public", public)
    )

    fun sharePreset(id: String, users: List<String>) = send(
        JSONObject().put("action", "share_preset").put("id", id).put("users", JSONArray(users))
    )

    // Named, so the server lists only the accounts that can use that
    // preset's aux.
    fun requestShareTargets(id: String) = send(
        JSONObject().put("action", "list_share_targets").put("id", id)
    )

    private fun parsePresets(json: JSONObject): List<Preset> {
        val items = json.optJSONArray("items")

        // A server from before owners sends names alone, all of them open
        // to everyone - which is what they become here.
        if (items == null) {
            val names = json.optJSONArray("presets") ?: JSONArray()
            return (0 until names.length()).map {
                Preset(
                    id = "", name = names.getString(it), owner = null, mine = false,
                    public = true, sharedWithMe = false, sharedWith = emptyList()
                )
            }
        }

        return (0 until items.length()).map {
            val item = items.getJSONObject(it)
            val shared = item.optJSONArray("shared_with") ?: JSONArray()
            val sharedNames = item.optJSONArray("shared_with_names") ?: JSONArray()
            Preset(
                id = item.getString("id"),
                name = item.getString("name"),
                owner = if (item.isNull("owner")) null else item.optString("owner"),
                mine = item.optBoolean("mine", false),
                public = item.optBoolean("public", false),
                sharedWithMe = item.optBoolean("shared_with_me", false),
                sharedWith = (0 until shared.length()).map { i -> shared.getString(i) },
                aux = if (item.isNull("aux")) null else item.optInt("aux"),
                auxName = if (item.isNull("aux_name")) null else item.optString("aux_name"),
                ownerName = if (item.isNull("owner_name")) null else item.optString("owner_name"),
                sharedWithNames = (0 until sharedNames.length()).map { i -> sharedNames.getString(i) }
            )
        }
    }

    private fun send(json: JSONObject) {
        // REMOVE WITH DEMO MODE.
        if (demoMode) {
            DemoMixer.handle(json)
            return
        }

        webSocket?.send(json.toString())
    }

    /**
     * The demo console's way back in: what it hands over is parsed by
     * exactly the code a real server's reply is.
     *
     * REMOVE WITH DEMO MODE.
     */
    internal fun deliverDemoMessage(text: String) {
        if (!demoMode) return
        handleMessage(text)
    }

    private fun handleMessage(text: String) {
        val json = JSONObject(text)

        when (json.optString("type")) {
            "login_result" -> {
                val ok = json.optBoolean("ok", false)
                val message = json.optString("message").takeIf { it.isNotEmpty() }
                val token = json.optString("token").takeIf { it.isNotEmpty() }
                presetsAllowed = ok && json.optBoolean("presets", false)
                muteAllowed = !ok || json.optBoolean("mute", true)
                mixerControlAllowed = ok && json.optBoolean("mixer_control", false)
                personalizationAllowed = ok && json.optBoolean("personalization", false)
                readHeadAmpRanges(json.optJSONObject("head_amp"))
                val sosOptions = json.optJSONArray("sos_options")
                // Open SOS calls, for an account that clears them - see SosAlerts.
                val sosAlerts = json.optJSONArray("sos_alerts")
                onMain {
                    if (ok) {
                        Profile.onLogin(json)
                        Sos.onOptions(sosOptions)
                        SosAlerts.onLogin(sosAlerts)
                    }
                    listener?.onLoginResult(ok, message, token)
                }
                // The full profile, picture included, for the menu's header.
                if (ok && json.optBoolean("profile", false)) requestProfile()
            }

            "auxes" -> {
                val arr = json.getJSONArray("auxes")
                val list = (0 until arr.length()).map {
                    val o = arr.getJSONObject(it)
                    AuxBus(
                        o.getInt("index"),
                        o.getString("name"),
                        o.optBoolean("stereo", true)
                    )
                }
                onMain {
                    listener?.onAuxes(list)
                    ServerSync.onAuxes()
                }
            }

            "aux_users" -> onMain { AuxUsers.onMessage(json) }

            "banks" -> {
                val arr = json.getJSONArray("banks")
                val list = (0 until arr.length()).map { arr.getString(it) }
                val layers = json.optJSONArray("layers")?.let(::parseBankLayers)
                onMain {
                    if (layers != null) listener?.onBankLayers(layers)
                    listener?.onBanks(list)
                }
            }

            "levels" -> {
                // Mixer-mode frames carry no bus - see MIXER_AUX.
                val aux = json.optInt("aux", MIXER_AUX)
                // isNull first: optString turns a JSON null - a console
                // whose snapshot has not been read yet - into "null".
                liveSnapshot = if (json.isNull("snapshot")) null
                    else json.optString("snapshot").takeIf { it.isNotEmpty() }
                bankSlots = json.optJSONArray("slots")?.let { slots ->
                    (0 until slots.length()).map { if (slots.isNull(it)) null else slots.optInt(it) }
                }
                val arr = json.getJSONArray("channels")
                val list = (0 until arr.length()).map {
                    val o = arr.getJSONObject(it)
                    ChannelState(
                        channel = o.getInt("channel"),
                        name = o.getString("name"),
                        level = if (o.isNull("level")) null else o.getDouble("level"),
                        pan = if (o.isNull("pan")) null else o.getDouble("pan"),
                        muted = o.getBoolean("muted"),
                        stereo = o.optBoolean("stereo", false),
                        gain = if (o.isNull("gain")) null else o.optDouble("gain"),
                        trim = if (o.isNull("trim")) null else o.optDouble("trim"),
                        delayMs = if (o.isNull("delay_ms")) null else o.optDouble("delay_ms").takeIf { !it.isNaN() },
                        delayOn = o.optBoolOrNull("delay_on"),
                        insertA = o.optJSONObject("insert_a")?.let(::parseInsert),
                        kind = o.optString("kind").takeIf { !o.isNull("kind") && it.isNotEmpty() },
                        label = o.optString("label").takeIf { !o.isNull("label") && it.isNotEmpty() },
                        metered = o.optBoolean("metered", false),
                        processing = o.optBoolean("processing", false),
                        hardMuted = o.optBoolOrNull("hard_mute"),
                        insertB = o.optJSONObject("insert_b")?.let(::parseInsert),
                        fineDelay = if (o.isNull("fine_delay")) null else o.optDouble("fine_delay").takeIf { !it.isNaN() },
                        phantom = o.optBoolean("phantom", false),
                        altGain = if (o.isNull("alt_gain")) null else o.optDouble("alt_gain"),
                        altPhantom = o.optBoolean("alt_phantom", false),
                        altIn = o.optBoolean("alt_in", false),
                        altAvailable = o.optBoolean("alt_available", false),
                        eqIn = o.optBoolOrNull("eq_in"),
                        eq = o.optJSONArray("eq_summary")?.let {
                            parseEqSummary(
                                o.getInt("channel"), it,
                                isInput = o.isNull("kind") ||
                                    o.optString("kind").let { k -> k.isEmpty() || k == "Input_Channels" }
                            )
                        },
                        compIn = o.optBoolOrNull("comp_in"),
                        gateIn = o.optBoolOrNull("gate_in"),
                        dynamics = o.optJSONArray("dyn_summary")?.let {
                            parseDynSummary(o.getInt("channel"), it)
                        },
                        // phase_state is the console's value, 0..3. An
                        // older server sends only the "phase" bool, which
                        // cannot tell 3 from 1 - falling back to it loses
                        // which leg is inverted but still lights the
                        // button, which is what that server could do too.
                        phase = if (o.has("phase_state")) {
                            o.optInt("phase_state", PHASE_NORMAL)
                        } else if (o.optBoolean("phase", false)) {
                            PHASE_INVERTED
                        } else {
                            PHASE_NORMAL
                        }
                    )
                }
                onMain {
                    listener?.onLevels(aux, list)
                    if (aux == MIXER_AUX) ServerSync.onMixerLevels()
                }
            }

            "meters" -> {
                val arr = json.getJSONArray("meters")
                val map = HashMap<Int, MeterLevels>(arr.length())

                for (i in 0 until arr.length()) {
                    // Positional [channel, peakL, rmsL, peakR, rmsR] -
                    // see RemoteServer._meter_states for why it is not
                    // an object.
                    val row = arr.getJSONArray(i)
                    map[row.getInt(0)] = MeterLevels(
                        leftPeak = row.optDoubleOrNull(1),
                        leftRms = row.optDoubleOrNull(2),
                        rightPeak = row.optDoubleOrNull(3),
                        rightRms = row.optDoubleOrNull(4)
                    )
                }

                meterSequence++
                val sequence = meterSequence
                onMain { listener?.onMeters(sequence, map) }
            }

            "eq" -> {
                val eq = parseEq(json)
                onMain { listener?.onEq(eq) }
            }

            "dynamics" -> {
                val dynamics = parseDynamics(json)
                onMain { listener?.onDynamics(dynamics) }
            }

            "custom_banks" -> {
                val bankArr = json.getJSONArray("banks")
                val banks = (0 until bankArr.length()).map {
                    val o = bankArr.getJSONObject(it)
                    val chArr = o.optJSONArray("channels") ?: JSONArray()
                    CustomBank(
                        name = o.getString("name"),
                        channels = (0 until chArr.length()).map { i -> chArr.getInt(i) }
                    )
                }

                val chanArr = json.optJSONArray("channels") ?: JSONArray()
                val channels = (0 until chanArr.length()).map {
                    val o = chanArr.getJSONObject(it)
                    BankChannel(o.getInt("channel"), o.getString("name"))
                }

                onMain { listener?.onCustomBanks(banks, channels) }
            }

            "presets" -> {
                val list = parsePresets(json)
                onMain { listener?.onPresets(list) }
            }

            "share_targets" -> {
                val arr = json.optJSONArray("users") ?: JSONArray()
                val users = (0 until arr.length()).map { arr.getString(it) }
                val namesJson = json.optJSONObject("names")
                val names = users.associateWith { namesJson?.optString(it, it) ?: it }
                onMain { listener?.onShareTargets(users, names) }
            }

            "preset_saved" -> {
                val name = json.getString("name")
                onMain { listener?.onPresetSaved(name) }
            }

            "preset_loaded" -> {
                val name = json.getString("name")
                onMain { listener?.onPresetLoaded(name) }
            }

            "error" -> {
                val message = json.optString("message", "Unknown error")
                onMain {
                    if (!Sos.claimsError(message)) {
                        listener?.onError(friendlyServerMessage(message))
                    }
                }
            }

            // Not through the screen listener either: the SOS button is
            // on every screen, not one.
            "sos_sent" -> onMain { Sos.onSent() }

            // An SOS for a sound tech to clear, and one cleared - see SosAlerts.
            "sos_alert" -> onMain { SosAlerts.onAlert(json) }
            "sos_cleared" -> onMain { SosAlerts.onCleared(json) }

            // The SOS choices changed: a snapshot with its own list was
            // recalled, or the sound engineer edited them.
            "sos_options" -> {
                val sosOptions = json.optJSONArray("options") ?: JSONArray()
                onMain { Sos.onOptions(sosOptions) }
            }

            // Not through the screen listener: chat arrives on every
            // screen, and only the chat screen draws it - see Chat.
            "chat_history" -> {
                val items = json.optJSONArray("messages") ?: JSONArray()
                onMain { Chat.onHistory(items) }
            }

            "chat" -> {
                val message = json.optJSONObject("message") ?: return
                onMain { Chat.onMessage(message) }
            }

            // Not through the screen listener: the menu header and the
            // profile screen both draw it - see Profile.
            "profile" -> onMain { Profile.onProfile(json) }
            "profile_result" -> onMain { Profile.onResult(json) }
            "picture" -> onMain { Chat.onPicture(json) }

            // Not through the screen listener: it moves the app between
            // screens, which is no one screen's job.
            "sync" -> {
                val syncing = json.optBoolean("syncing", false)
                onMain { ServerSync.onSyncState(syncing) }
            }
        }
    }

    private fun parseEq(json: JSONObject): ChannelEq {
        val arr = json.optJSONArray("bands") ?: JSONArray()
        val byNumber = (0 until arr.length()).mapNotNull { arr.optJSONObject(it) }
            .associateBy { it.optInt("band") }

        // Every band in console order, whatever arrived - a band the
        // server left out reads the same as one it has no values for.
        // Four on an input; a bus sends eight, so the count is taken from
        // what it sent.
        val count = byNumber.keys.maxOrNull()?.coerceAtLeast(EQ_BAND_COUNT) ?: EQ_BAND_COUNT
        val bands = (1..count).map { band ->
            val o = byNumber[band] ?: return@map EqBand(band)
            EqBand(
                band = band,
                on = o.optBoolOrNull("on"),
                freq = o.optDoubleOrNull("freq"),
                gain = o.optDoubleOrNull("gain"),
                q = o.optDoubleOrNull("q"),
                curve = if (o.isNull("curve")) null else o.optInt("curve")
            )
        }

        fun filter(key: String): EqFilter {
            val o = json.optJSONObject(key) ?: return EqFilter()
            return EqFilter(o.optBoolOrNull("in"), o.optDoubleOrNull("freq"))
        }

        return ChannelEq(
            channel = json.optInt("channel"),
            eqIn = json.optBoolOrNull("eq_in"),
            bands = bands,
            loFilter = filter("lo_filter"),
            hiFilter = filter("hi_filter"),
            hasFilters = json.optBoolean("filters", true)
        )
    }

    /**
     * A strip's EQ from the positional row RemoteServer._eq_summary sends:
     * [eq_in, lo_in, lo_freq, hi_in, hi_freq, then on, freq, gain, q,
     * curve per band]. Null for a row too short to be one. A bus's row
     * carries eight bands and null filters, so the band count is read off
     * the row's length, and a strip that is not an input has no filters.
     */
    private fun parseEqSummary(channel: Int, row: JSONArray, isInput: Boolean = true): ChannelEq? {
        val count = (row.length() - EQ_SUMMARY_HEAD) / EQ_SUMMARY_BAND
        if (count < EQ_BAND_COUNT) return null

        fun flag(i: Int): Boolean? = if (row.isNull(i)) null else row.optInt(i) != 0

        val bands = (1..count).map { band ->
            val at = EQ_SUMMARY_HEAD + (band - 1) * EQ_SUMMARY_BAND
            EqBand(
                band = band,
                on = flag(at),
                freq = row.optDoubleOrNull(at + 1),
                gain = row.optDoubleOrNull(at + 2),
                q = row.optDoubleOrNull(at + 3),
                curve = if (row.isNull(at + 4)) null else row.optInt(at + 4)
            )
        }

        return ChannelEq(
            channel = channel,
            eqIn = flag(0),
            bands = bands,
            loFilter = EqFilter(flag(1), row.optDoubleOrNull(2)),
            hiFilter = EqFilter(flag(3), row.optDoubleOrNull(4)),
            hasFilters = isInput
        )
    }

    /**
     * A strip's dynamics from RemoteServer._dyn_summary's positional row:
     * [comp_in, comp_thresh, comp_ratio, comp_gain, gate_in, gate_thresh,
     * gate_range, gate_mode, gate_ratio, gate_gain]. The last three came
     * with desktop 1.22.0; an older server's seven-long row reads as a
     * plain gate. Null for a row too short to be one.
     */
    private fun parseDynSummary(channel: Int, row: JSONArray): ChannelDynamics? {
        if (row.length() < 7) return null

        fun flag(i: Int): Boolean? = if (row.isNull(i)) null else row.optInt(i) != 0
        fun values(vararg pairs: Pair<String, Int>) =
            pairs.mapNotNull { (key, i) -> row.optDoubleOrNull(i)?.let { key to it } }.toMap()

        return ChannelDynamics(
            channel = channel,
            comp = DynSection(flag(0), values("thresh" to 1, "ratio" to 2, "gain" to 3)),
            gate = DynSection(
                flag(4),
                values("thresh" to 5, "range" to 6, "ratio" to 8, "gain" to 9),
                mode = row.optDoubleOrNull(7)?.toInt()
            )
        )
    }

    private fun parseDynamics(json: JSONObject): ChannelDynamics {
        fun section(key: String, params: List<DynParam>): DynSection {
            val o = json.optJSONObject(key) ?: return DynSection()
            // Multiband's band switches ride along as 0/1 under band_in_n.
            val keys = params.map { it.key } + (1..3).map { "band_in_$it" }
            val values = keys.mapNotNull { k -> o.optDoubleOrNull(k)?.let { k to it } }
            return DynSection(
                isIn = o.optBoolOrNull("in"),
                values = values.toMap(),
                mode = if (o.isNull("mode")) null else o.optInt("mode"),
                knee = if (o.isNull("knee")) null else o.optInt("knee")
            )
        }

        return ChannelDynamics(
            channel = json.optInt("channel"),
            comp = section("comp", DynParam.comp),
            gate = section("gate", DynParam.gate)
        )
    }

    private fun onMain(action: () -> Unit) {
        mainHandler.post(action)
    }
}

// Translates RemoteServer's raw protocol error strings (services/remote_server.py)
// into wording that reads as a plain user-facing message rather than a log line -
// permission rejections in particular get an explicit "Access denied" prefix so
// they can't be mistaken for a network problem. Anything not recognized here is
// already a plain sentence from the server, so it's passed through unchanged.
private fun friendlyServerMessage(raw: String): String = when (raw) {
    "Not permitted for the current snapshot" -> MixerClient.SNAPSHOT_DENIED
    "Not permitted for this aux" -> "Access denied: not permitted for this aux"
    "Not permitted for presets" -> "Access denied: not permitted for presets"
    "Not permitted for mixer control" ->
        "Access denied: not permitted for full mixer control"
    "Not permitted for personalization" ->
        "Access denied: not permitted to rename channels"
    "Mixer not connected" -> "Mixer not connected - try again shortly"
    "Not authenticated" -> "Not logged in"
    else -> raw
}

/** Null where the console reported its no-signal sentinel. */
data class MeterLevels(
    val leftPeak: Double?,
    val leftRms: Double?,
    val rightPeak: Double?,
    val rightRms: Double?
)

// The eq_summary row's shape: five leading values, then five per band.
private const val EQ_SUMMARY_HEAD = 5
private const val EQ_SUMMARY_BAND = 5

private fun JSONArray.optDoubleOrNull(index: Int): Double? =
    if (isNull(index)) null else optDouble(index)

// isNull is true for a missing key as well as an explicit null, so both
// read as "not reported yet".
private fun JSONObject.optDoubleOrNull(key: String): Double? =
    if (isNull(key)) null else optDouble(key).takeUnless { it.isNaN() }

private fun JSONObject.optBoolOrNull(key: String): Boolean? =
    if (isNull(key)) null else optBoolean(key)

private fun parseInsert(o: JSONObject) = InsertState(
    inOn = o.optBoolOrNull("in"),
    phantom = o.optBoolOrNull("phantom"),
    gain = if (o.isNull("gain")) null else o.optDouble("gain").takeIf { !it.isNaN() },
    pad = o.optBoolOrNull("pad"),
)

// Head-amp dial ranges, in dB, used until a server states its own (see
// MixerClient.gainRange). One range per parameter: the desk stores gain
// over -20..+60 and trim over -40..+40, which the official app's own
// parameter table confirms for gain and narrows for trim - see
// docs/mixer_protocol/PROTOCOL.md, "Head-amp ranges".
//
// Both dials used to sweep the union of the two, -40..+60, so that they
// read alike. That cost gain 20 dB of dead travel at the bottom, where
// the desk clamps every value back to -20.
val HEAD_AMP_GAIN_RANGE = -20.0..60.0
val HEAD_AMP_TRIM_RANGE = -40.0..40.0
