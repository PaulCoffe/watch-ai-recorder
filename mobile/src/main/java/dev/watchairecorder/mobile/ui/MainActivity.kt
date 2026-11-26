package dev.watchairecorder.mobile.ui

import android.net.Uri
import android.os.Bundle
import androidx.activity.ComponentActivity
import androidx.activity.compose.setContent
import androidx.activity.enableEdgeToEdge
import androidx.lifecycle.viewmodel.compose.viewModel
import androidx.navigation.NavType
import androidx.navigation.compose.NavHost
import androidx.navigation.compose.composable
import androidx.navigation.compose.rememberNavController
import androidx.navigation.navArgument
import dev.watchairecorder.mobile.ui.screens.FeedScreen
import dev.watchairecorder.mobile.ui.screens.SessionDetailScreen
import dev.watchairecorder.mobile.ui.screens.SettingsScreen
import dev.watchairecorder.mobile.ui.theme.WatchAiTheme

class MainActivity : ComponentActivity() {
    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        enableEdgeToEdge()
        setContent {
            WatchAiTheme {
                val navController = rememberNavController()
                val viewModel: MainViewModel = viewModel()

                NavHost(
                    navController = navController,
                    startDestination = "feed",
                ) {
                    composable("feed") {
                        FeedScreen(
                            viewModel = viewModel,
                            onSessionClick = { sessionId ->
                                navController.navigate("detail/${Uri.encode(sessionId)}")
                            },
                            onSettingsClick = {
                                navController.navigate("settings")
                            },
                        )
                    }
                    composable(
                        route = "detail/{sessionId}",
                        arguments = listOf(navArgument("sessionId") { type = NavType.StringType }),
                    ) { backStackEntry ->
                        val sessionId = backStackEntry.arguments?.getString("sessionId").orEmpty()
                        SessionDetailScreen(
                            sessionId = sessionId,
                            viewModel = viewModel,
                            onBack = { navController.popBackStack() },
                        )
                    }
                    composable("settings") {
                        SettingsScreen(
                            viewModel = viewModel,
                            onBack = { navController.popBackStack() },
                        )
                    }
                }
            }
        }
    }
}
