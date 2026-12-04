package top.youzix.bang

import android.os.Build
import android.os.Bundle
import androidx.activity.ComponentActivity
import androidx.activity.compose.setContent
import androidx.activity.enableEdgeToEdge
import androidx.compose.foundation.background
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.SideEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.graphicsLayer
import androidx.compose.animation.core.Animatable
import androidx.compose.animation.core.spring
import androidx.compose.foundation.isSystemInDarkTheme
import top.youzix.bang.ui.welcome.WelcomeScreen
import androidx.core.view.WindowCompat
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import androidx.lifecycle.viewmodel.compose.viewModel
import androidx.lifecycle.viewmodel.initializer
import androidx.lifecycle.viewmodel.viewModelFactory
import top.youzix.bang.data.UpdateChecker
import top.youzix.bang.data.UpdateInfo
import top.youzix.bang.ui.AppNavHost
import top.youzix.bang.ui.LoginDialog
import top.youzix.bang.ui.MiuixHost
import top.youzix.bang.ui.UpdateDialog
import top.yukonga.miuix.kmp.theme.MiuixTheme
import top.youzix.bang.ui.YzTheme
import top.youzix.bang.ui.pageBackdropModifier
import top.yukonga.miuix.kmp.material.isRenderEffectSupported

class MainActivity : ComponentActivity() {
    override fun onCreate(savedInstanceState: Bundle?) {
        enableEdgeToEdge()
        super.onCreate(savedInstanceState)
        CrashHandler.install(this)
        if (CrashHandler.pendingLog(this) != null) {
            startActivity(android.content.Intent(this, CrashActivity::class.java))
            finish()
            return
        }

        val agreementPrefs = getSharedPreferences("yz_agreement", MODE_PRIVATE)
        val welcomePrefs = getSharedPreferences("yz_welcome", MODE_PRIVATE)

        setContent {
            var welcomeDone by remember {
                mutableStateOf(welcomePrefs.getBoolean("seen", false))
            }
            if (!welcomeDone) {
                WelcomeScreen(
                    dark = isSystemInDarkTheme(),
                    onEnter = {
                        welcomePrefs.edit().putBoolean("seen", true).apply()
                        welcomeDone = true
                    },
                )
                return@setContent
            }
            var updateInfo by remember { mutableStateOf<UpdateInfo?>(null) }
            var updateChecked by remember { mutableStateOf(false) }

            LaunchedEffect(Unit) {
                if (!updateChecked) {
                    updateChecked = true
                    updateInfo = UpdateChecker.check()
                }
            }
            val viewModel: MainViewModel = viewModel(
                factory = viewModelFactory {
                    initializer { MainViewModel(application) }
                },
            )
            val state by viewModel.state.collectAsStateWithLifecycle()
            val settings by viewModel.settings.collectAsStateWithLifecycle()

            LaunchedEffect(Unit) { viewModel.restoreCloudSession() }

            YzTheme(
                theme = settings.theme,
                dynamicColor = settings.dynamicColor,
                amoled = settings.amoled,
            ) {
                val dark = YzTheme.isDark
                SideEffect {
                    WindowCompat.getInsetsController(window, window.decorView).apply {
                        isAppearanceLightStatusBars = !dark
                        isAppearanceLightNavigationBars = !dark
                    }
                }

                val os4 = Build.VERSION.SDK_INT >= Build.VERSION_CODES.TIRAMISU &&
                    isRenderEffectSupported()

                val entrance = remember { Animatable(0f) }
                var loginReady by remember { mutableStateOf(false) }
                LaunchedEffect(Unit) {
                    // 回弹入场：dampingRatio < 1 会有一次轻微过冲。
                    entrance.animateTo(1f, spring(dampingRatio = 0.5f, stiffness = 300f))
                    loginReady = true
                }
                MiuixHost(
                    useOs4 = os4,
                    useBlur = os4,
                    modifier = Modifier
                        .fillMaxSize()
                        .graphicsLayer {
                            alpha = entrance.value.coerceIn(0f, 1f)
                            val scale = 0.92f + 0.08f * entrance.value
                            scaleX = scale
                            scaleY = scale
                        },
                ) { scope ->
                    Box(
                        modifier = Modifier
                            .fillMaxSize()
                            .then(scope.pageBackdropModifier),
                    ) {
                        Box(
                            modifier = Modifier
                                .fillMaxSize()
                                .background(MiuixTheme.colorScheme.background),
                        )
                        AppNavHost(state, viewModel, scope)
                        if (loginReady && state.account == null && state.meta == null && !state.demo) {
                            LoginDialog(state, viewModel)
                        }
                    }
                }
                updateInfo?.let { info ->
                    UpdateDialog(info = info, onDismiss = { updateInfo = null })
                }
            }
        }
    }
}
