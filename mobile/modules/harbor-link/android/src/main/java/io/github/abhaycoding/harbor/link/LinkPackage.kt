package io.github.abhaycoding.harbor.link

import android.app.Application
import android.content.Context
import expo.modules.core.interfaces.ApplicationLifecycleListener
import expo.modules.core.interfaces.Package

/** Runs before any screen or background task, so photo backup has the rules too. */
class LinkPackage : Package {
  override fun createApplicationLifecycleListeners(context: Context): List<ApplicationLifecycleListener> =
    listOf(object : ApplicationLifecycleListener {
      override fun onCreate(application: Application) {
        Trust.load(application)
        Trust.install()
      }
    })
}
