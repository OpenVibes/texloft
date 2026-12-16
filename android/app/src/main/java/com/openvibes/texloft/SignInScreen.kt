package com.openvibes.texloft

import android.content.Intent
import androidx.compose.foundation.BorderStroke
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.text.KeyboardActions
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.text.input.ImeAction
import androidx.compose.ui.text.input.KeyboardCapitalization
import androidx.compose.ui.text.input.KeyboardType
import androidx.compose.ui.text.input.PasswordVisualTransformation
import androidx.compose.ui.unit.dp
import kotlinx.coroutines.delay
import kotlinx.coroutines.launch
import org.json.JSONObject

@Composable
fun SignInScreen(
    store: Store,
    intent: Intent?,
    onSignedIn: (base: String, result: JSONObject) -> Unit,
) {
    val p = LocalPalette.current
    val scope = rememberCoroutineScope()

    var server by rememberSaveable { mutableStateOf(store.server) }
    var email by rememberSaveable { mutableStateOf(store.lastEmail) }
    var password by remember { mutableStateOf("") }
    var name by rememberSaveable { mutableStateOf("") }
    var inviteRaw by rememberSaveable { mutableStateOf("") }
    var joinMode by rememberSaveable { mutableStateOf(false) }

    var authState by remember { mutableStateOf<AuthState?>(null) }
    var inviteInfo by remember { mutableStateOf<InviteInfo?>(null) }
    var busy by remember { mutableStateOf(false) }
    var error by remember { mutableStateOf("") }

    // Probe server /auth/state quietly when server address stabilizes
    LaunchedEffect(server) {
        if (server.isBlank()) {
            authState = null
            return@LaunchedEffect
        }
        delay(450)
        authState = runCatching {
            val base = Api.normalize(server)
            AuthState.from(Api(base).get("auth/state"))
        }.getOrNull()
    }

    // Parse pasted invite link (may also contain server URL)
    LaunchedEffect(inviteRaw, server) {
        if (!joinMode || inviteRaw.isBlank()) {
            inviteInfo = null
            return@LaunchedEffect
        }
        val parsed = parseInviteLink(inviteRaw) ?: return@LaunchedEffect
        val (inviteServer, token) = parsed
        if (!inviteServer.isNullOrBlank() && server.isBlank()) {
            server = inviteServer
        }
        val targetServer = inviteServer ?: server
        if (targetServer.isBlank()) return@LaunchedEffect
        delay(300)
        inviteInfo = runCatching {
            val base = Api.normalize(targetServer)
            val info = InviteInfo.from(Api(base).get("auth/invite/$token"))
            if (!info.email.isNullOrBlank() && email.isBlank()) email = info.email
            info
        }.getOrNull()
    }

    suspend fun submit(forceRegister: Boolean = false) {
        busy = true
        error = ""
        try {
            val parsedInvite = if (joinMode) parseInviteLink(inviteRaw) else null
            val rawSrv = parsedInvite?.first?.takeIf { server.isBlank() } ?: server
            val base = Api.normalize(rawSrv)
            val api = Api(base)
            val state = runCatching { AuthState.from(api.get("auth/state")) }.getOrNull()
            if (state != null) authState = state
            val isOwnerSetup = state?.needsOwner == true
            val isRegister = forceRegister || isOwnerSetup || joinMode

            if (isRegister) {
                val minLen = state?.passwordMin ?: 10
                if (password.length < minLen) {
                    error = "Use at least $minLen characters for your password."
                    return
                }
                val body = json(
                    "email" to email.trim(),
                    "password" to password,
                    "name" to name.trim().ifBlank { null },
                    "invite" to parsedInvite?.second,
                )
                val res = api.post("auth/register", body)
                onSignedIn(base, res)
            } else {
                val body = json(
                    "email" to email.trim(),
                    "password" to password,
                    "device" to "Texloft Android",
                )
                val res = api.post("auth/login", body)
                onSignedIn(base, res)
            }
        } catch (e: Exception) {
            error = e.localizedMessage ?: "Sign-in failed"
        } finally {
            busy = false
        }
    }

    // Debug-only auto-login test hook
    LaunchedEffect(intent) {
        if (BuildConfig.DEBUG && intent?.hasExtra("test_server") == true) {
            server = intent.getStringExtra("test_server").orEmpty()
            email = intent.getStringExtra("test_email").orEmpty()
            password = intent.getStringExtra("test_password").orEmpty()
            if (server.isNotBlank() && email.isNotBlank() && password.isNotEmpty()) {
                submit(forceRegister = false)
            }
        }
    }

    val isOwnerSetup = authState?.needsOwner == true
    val passwordMin = authState?.passwordMin ?: 10

    Scaffold(containerColor = p.ground) { pad ->
        Column(
            modifier = Modifier
                .fillMaxSize()
                .padding(pad)
                .imePadding()
                .verticalScroll(rememberScrollState())
                .padding(horizontal = 20.dp, vertical = 28.dp),
            verticalArrangement = Arrangement.spacedBy(16.dp),
        ) {
            Spacer(Modifier.height(12.dp))
            Column(verticalArrangement = Arrangement.spacedBy(4.dp)) {
                Text(
                    "Texloft",
                    style = MaterialTheme.typography.headlineMedium,
                    color = p.ink,
                )
                Text(
                    "Every draft finds its shelf.",
                    style = MaterialTheme.typography.bodyMedium,
                    color = p.accent,
                )
            }

            Panel {
                Row(
                    modifier = Modifier.fillMaxWidth(),
                    horizontalArrangement = Arrangement.SpaceBetween,
                    verticalAlignment = Alignment.CenterVertically,
                ) {
                    Text(
                        when {
                            isOwnerSetup -> "Create owner account"
                            joinMode -> "Join with invite"
                            else -> "Sign in"
                        },
                        style = MaterialTheme.typography.titleLarge,
                        color = p.ink,
                    )
                    if (!isOwnerSetup) {
                        TextButton(
                            onClick = {
                                joinMode = !joinMode
                                error = ""
                            },
                            contentPadding = PaddingValues(horizontal = 8.dp, vertical = 2.dp),
                        ) {
                            Text(if (joinMode) "Sign in instead" else "Have an invite?", color = p.accent)
                        }
                    }
                }

                if (joinMode && !isOwnerSetup) {
                    OutlinedTextField(
                        value = inviteRaw,
                        onValueChange = { inviteRaw = it },
                        modifier = Modifier.fillMaxWidth(),
                        label = { Text("Invite link or token") },
                        placeholder = { Text("http://100.64.0.1:8950/app/#/join/…") },
                        singleLine = true,
                        keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.Uri, imeAction = ImeAction.Next),
                    )
                    inviteInfo?.let { info ->
                        MutedText("Invited by ${info.invitedBy} as ${info.role}")
                    }
                }

                OutlinedTextField(
                    value = server,
                    onValueChange = { server = it },
                    modifier = Modifier.fillMaxWidth(),
                    label = { Text("Server address") },
                    placeholder = { Text("http://100.64.0.1:8950") },
                    singleLine = true,
                    keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.Uri, imeAction = ImeAction.Next),
                )

                if (isOwnerSetup || joinMode) {
                    OutlinedTextField(
                        value = name,
                        onValueChange = { name = it },
                        modifier = Modifier.fillMaxWidth(),
                        label = { Text("Your name (optional)") },
                        singleLine = true,
                        keyboardOptions = KeyboardOptions(capitalization = KeyboardCapitalization.Words, imeAction = ImeAction.Next),
                    )
                }

                OutlinedTextField(
                    value = email,
                    onValueChange = { email = it },
                    modifier = Modifier.fillMaxWidth(),
                    label = { Text("Email") },
                    placeholder = { Text("you@example.com") },
                    singleLine = true,
                    keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.Email, imeAction = ImeAction.Next),
                )

                val canSubmit = !busy && server.isNotBlank() && email.isNotBlank() && password.isNotEmpty() &&
                    (!joinMode || inviteRaw.isNotBlank() || authState?.registration == "open")

                OutlinedTextField(
                    value = password,
                    onValueChange = { password = it },
                    modifier = Modifier.fillMaxWidth(),
                    label = { Text("Password") },
                    singleLine = true,
                    visualTransformation = PasswordVisualTransformation(),
                    keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.Password, imeAction = ImeAction.Go),
                    keyboardActions = KeyboardActions(onGo = { if (canSubmit) scope.launch { submit() } }),
                )

                if (isOwnerSetup || joinMode) {
                    MutedText("Use at least $passwordMin characters.")
                }

                ErrorBanner(error)

                Button(
                    onClick = { scope.launch { submit() } },
                    enabled = canSubmit,
                    modifier = Modifier.fillMaxWidth(),
                    shape = CardShape,
                    colors = ButtonDefaults.buttonColors(
                        containerColor = p.accent,
                        contentColor = p.onAccent,
                    ),
                ) {
                    Text(
                        when {
                            busy -> "Connecting…"
                            isOwnerSetup -> "Create owner account"
                            joinMode -> "Create account"
                            else -> "Sign in"
                        }
                    )
                }

                if (!isOwnerSetup && !joinMode && authState?.registration == "open") {
                    OutlinedButton(
                        onClick = { scope.launch { submit(forceRegister = true) } },
                        enabled = !busy && server.isNotBlank() && email.isNotBlank() && password.length >= passwordMin,
                        modifier = Modifier.fillMaxWidth(),
                        shape = CardShape,
                        border = BorderStroke(1.dp, p.line),
                    ) {
                        Text("Create new account", color = p.accent)
                    }
                }
            }

            MutedText("A plain http:// address is fine on your own private network.")
        }
    }
}
