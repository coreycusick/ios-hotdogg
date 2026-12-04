package com.hotdogg.camera

import android.Manifest
import android.content.ContentUris
import android.content.ContentValues
import android.content.Context
import android.content.Intent
import android.content.pm.PackageManager
import android.graphics.Canvas
import android.graphics.Color
import android.graphics.Paint
import android.graphics.Path
import android.graphics.RectF
import android.hardware.camera2.CameraCharacteristics
import android.location.Location
import android.location.LocationManager
import android.media.AudioManager
import android.media.MediaActionSound
import android.net.Uri
import android.os.Bundle
import android.os.CountDownTimer
import android.os.Handler
import android.os.Looper
import android.provider.MediaStore
import android.util.Size
import android.view.Gravity
import android.view.KeyEvent
import android.view.MotionEvent
import android.view.ScaleGestureDetector
import android.view.View
import android.view.ViewGroup
import android.view.WindowManager
import android.widget.FrameLayout
import android.widget.HorizontalScrollView
import android.widget.ImageView
import android.widget.LinearLayout
import android.widget.SeekBar
import android.widget.TextView
import android.widget.Toast
import androidx.activity.ComponentActivity
import androidx.activity.result.contract.ActivityResultContracts
import androidx.camera.camera2.interop.Camera2CameraInfo
import androidx.camera.camera2.interop.Camera2Interop
import androidx.camera.core.AspectRatio
import androidx.camera.core.Camera
import androidx.camera.core.CameraFilter
import androidx.camera.core.CameraInfo
import androidx.camera.core.CameraSelector
import androidx.camera.core.DynamicRange
import androidx.camera.core.FocusMeteringAction
import androidx.camera.core.ImageAnalysis
import androidx.camera.core.ImageCapture
import androidx.camera.core.ImageCaptureException
import androidx.camera.core.MeteringPointFactory
import androidx.camera.core.Preview
import androidx.camera.core.SurfaceOrientedMeteringPointFactory
import androidx.camera.core.UseCase
import androidx.camera.core.UseCaseGroup
import androidx.camera.core.resolutionselector.AspectRatioStrategy
import androidx.camera.core.resolutionselector.ResolutionSelector
import android.hardware.camera2.CaptureRequest
import android.util.Range
import androidx.camera.lifecycle.ProcessCameraProvider
import androidx.camera.video.FallbackStrategy
import androidx.camera.video.MediaStoreOutputOptions
import androidx.camera.video.PendingRecording
import androidx.camera.video.Quality
import androidx.camera.video.QualitySelector
import androidx.camera.video.Recorder
import androidx.camera.video.Recording
import androidx.camera.video.VideoCapture
import androidx.camera.video.VideoRecordEvent
import androidx.camera.view.PreviewView
import androidx.camera.extensions.ExtensionMode
import androidx.camera.extensions.ExtensionsManager
import androidx.core.content.ContextCompat
import androidx.core.view.WindowCompat
import androidx.core.view.WindowInsetsCompat
import androidx.core.view.WindowInsetsControllerCompat
import androidx.lifecycle.lifecycleScope
import com.google.mlkit.vision.barcode.BarcodeScanner
import com.google.mlkit.vision.barcode.BarcodeScannerOptions
import com.google.mlkit.vision.barcode.BarcodeScanning
import com.google.mlkit.vision.barcode.common.Barcode
import com.google.mlkit.vision.common.InputImage
import java.text.SimpleDateFormat
import java.util.Date
import java.util.Locale
import java.util.concurrent.ExecutorService
import java.util.concurrent.Executors
import kotlin.math.max
import kotlin.math.min

class CameraActivity : ComponentActivity() {
    private data class Lens(val info: CameraInfo, val id: String, val facing: Int, val focal: Float, val label: String)

    private enum class Mode { PHOTO, VIDEO, PORTRAIT, MORE, NIGHT }
    private enum class Flash { OFF, AUTO, ON }

    private lateinit var root: FrameLayout
    private lateinit var previewView: PreviewView
    private lateinit var previewHost: FrameLayout
    private lateinit var topBar: LinearLayout
    private lateinit var modeStrip: LinearLayout
    private lateinit var zoomStrip: LinearLayout
    private lateinit var shutter: FrameLayout
    private lateinit var shutterOuter: View
    private lateinit var shutterInner: View
    private lateinit var galleryThumb: ImageView
    private lateinit var timerLabel: TextView
    private lateinit var zoomFloat: TextView
    private lateinit var exposurePanel: LinearLayout
    private lateinit var focusRing: FocusRing
    private lateinit var gridOverlay: GridOverlay
    private var provider: ProcessCameraProvider? = null
    private var extensions: ExtensionsManager? = null
    private var currentCamera: Camera? = null
    private var capture: ImageCapture? = null
    private var videoCapture: VideoCapture<Recorder>? = null
    private var recording: Recording? = null
    private var analyzer: ImageAnalysis? = null
    private var barcodeScanner: BarcodeScanner? = null
    private var cameraExecutor: ExecutorService = Executors.newSingleThreadExecutor()
    private var lenses = mutableListOf<Lens>()
    private var rearLenses = mutableListOf<Lens>()
    private var selectedLens: Lens? = null
    private var frontFacing = false
    private var mode = Mode.PHOTO
    private var flash = Flash.OFF
    private var timerSeconds = 0
    private var aspect = "3:4"
    private var selectedQuality = Quality.FHD
    private var selectedFps = 30
    private var lastUri: Uri? = null
    private var settingsPanel: View? = null
    private var gridEnabled = false
    private var qrEnabled = false
    private var locationEnabled = false
    private var soundEnabled = true
    private var volumeAction = "shutter"
    private var captureIntent: String? = null
    private var requestedOutput: Uri? = null
    private var shutterSound: MediaActionSound? = null
    private var countDown: CountDownTimer? = null
    private val mainHandler = Handler(Looper.getMainLooper())
    private var videoStartedAt = 0L
    private var videoTimerTask: Runnable? = null
    private var lastQrValue = ""
    private var scaleDetector: ScaleGestureDetector? = null
    private var scaleFactor = 1f
    private var photoRatio = AspectRatio.RATIO_4_3
    private var portraitAvailable = false
    private var nightAvailable = false

    private val permissionLauncher = registerForActivityResult(ActivityResultContracts.RequestMultiplePermissions()) {
        if (it[Manifest.permission.CAMERA] == true) startCameraProvider() else showPermissionMessage()
    }
    private val locationPermissionLauncher = registerForActivityResult(ActivityResultContracts.RequestPermission()) {
        locationEnabled = it
        prefs().edit().putBoolean("location", locationEnabled).apply()
        Toast.makeText(this, if (it) "Location tagging enabled" else "Location permission not granted", Toast.LENGTH_SHORT).show()
        if (settingsPanel != null) refreshSettings()
    }

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        window.addFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON)
        WindowCompat.setDecorFitsSystemWindows(window, false)
        WindowInsetsControllerCompat(window, window.decorView).let {
            it.hide(WindowInsetsCompat.Type.statusBars() or WindowInsetsCompat.Type.navigationBars())
            it.systemBarsBehavior = WindowInsetsControllerCompat.BEHAVIOR_SHOW_TRANSIENT_BARS_BY_SWIPE
        }
        captureIntent = intent?.action
        requestedOutput = intent?.getParcelableExtra(MediaStore.EXTRA_OUTPUT, Uri::class.java)
        if (captureIntent == MediaStore.ACTION_VIDEO_CAPTURE) mode = Mode.VIDEO
        loadPreferences()
        buildUi()
        askCameraPermissions()
    }

    private fun prefs() = getSharedPreferences("camera", Context.MODE_PRIVATE)

    private fun loadPreferences() {
        gridEnabled = prefs().getBoolean("grid", false)
        qrEnabled = prefs().getBoolean("qr", false)
        locationEnabled = prefs().getBoolean("location", false)
        soundEnabled = prefs().getBoolean("sound", true)
        volumeAction = prefs().getString("volume", "shutter") ?: "shutter"
        aspect = prefs().getString("aspect", "3:4") ?: "3:4"
    }

    private fun askCameraPermissions() {
        val needed = mutableListOf(Manifest.permission.CAMERA, Manifest.permission.READ_MEDIA_IMAGES, Manifest.permission.READ_MEDIA_VIDEO)
        if (ContextCompat.checkSelfPermission(this, Manifest.permission.RECORD_AUDIO) != PackageManager.PERMISSION_GRANTED) needed += Manifest.permission.RECORD_AUDIO
        if (needed.any { ContextCompat.checkSelfPermission(this, it) != PackageManager.PERMISSION_GRANTED }) permissionLauncher.launch(needed.toTypedArray())
        else startCameraProvider()
    }

    private fun showPermissionMessage() {
        Toast.makeText(this, "Camera access is required to use Camera", Toast.LENGTH_LONG).show()
    }

    private fun buildUi() {
        root = FrameLayout(this).apply { setBackgroundColor(Color.BLACK) }
        previewHost = FrameLayout(this).apply { setBackgroundColor(Color.BLACK) }
        previewView = PreviewView(this).apply {
            implementationMode = PreviewView.ImplementationMode.PERFORMANCE
            scaleType = PreviewView.ScaleType.FILL_CENTER
            setBackgroundColor(Color.BLACK)
        }
        previewHost.addView(previewView, FrameLayout.LayoutParams(-1, -1))
        root.addView(previewHost, FrameLayout.LayoutParams(-1, -1, Gravity.TOP or Gravity.CENTER_HORIZONTAL))
        gridOverlay = GridOverlay(this).apply { visibility = if (gridEnabled) View.VISIBLE else View.GONE }
        previewHost.addView(gridOverlay, FrameLayout.LayoutParams(-1, -1))

        topBar = LinearLayout(this).apply {
            orientation = LinearLayout.HORIZONTAL
            gravity = Gravity.CENTER_VERTICAL
            setPadding(dp(16), dp(28), dp(16), dp(6))
        }
        root.addView(topBar, FrameLayout.LayoutParams(-1, dp(76), Gravity.TOP))

        timerLabel = TextView(this).apply {
            text = "● 00:00"
            setTextColor(Color.WHITE)
            textSize = 15f
            gravity = Gravity.CENTER
            visibility = View.GONE
        }
        root.addView(timerLabel, FrameLayout.LayoutParams(-2, dp(42), Gravity.TOP or Gravity.CENTER_HORIZONTAL).apply { topMargin = dp(92) })

        zoomFloat = TextView(this).apply {
            textSize = 16f; setTextColor(Color.WHITE); setPadding(dp(13), dp(7), dp(13), dp(7))
            setBackgroundColor(0x66000000); gravity = Gravity.CENTER; visibility = View.GONE
        }
        root.addView(zoomFloat, FrameLayout.LayoutParams(-2, -2, Gravity.CENTER_HORIZONTAL or Gravity.CENTER_VERTICAL))

        focusRing = FocusRing(this).apply { visibility = View.GONE }
        previewHost.addView(focusRing, FrameLayout.LayoutParams(dp(72), dp(72)))
        exposurePanel = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL; gravity = Gravity.CENTER
            setPadding(dp(8), dp(10), dp(8), dp(10)); setBackgroundColor(0x77000000); visibility = View.GONE
        }
        root.addView(exposurePanel, FrameLayout.LayoutParams(dp(46), dp(220), Gravity.END or Gravity.CENTER_VERTICAL).apply { marginEnd = dp(18) })

        zoomStrip = LinearLayout(this).apply { gravity = Gravity.CENTER; orientation = LinearLayout.HORIZONTAL; setPadding(dp(8), dp(4), dp(8), dp(4)) }
        root.addView(zoomStrip, FrameLayout.LayoutParams(-1, dp(46), Gravity.BOTTOM).apply { bottomMargin = dp(214) })

        modeStrip = LinearLayout(this).apply { orientation = LinearLayout.HORIZONTAL; gravity = Gravity.CENTER; setPadding(dp(8), 0, dp(8), 0) }
        val modeScroll = HorizontalScrollView(this).apply {
            isHorizontalScrollBarEnabled = false; clipToPadding = false; addView(modeStrip)
        }
        root.addView(modeScroll, FrameLayout.LayoutParams(-1, dp(48), Gravity.BOTTOM).apply { bottomMargin = dp(160) })

        val bottom = LinearLayout(this).apply {
            orientation = LinearLayout.HORIZONTAL; gravity = Gravity.CENTER_VERTICAL; setPadding(dp(28), dp(5), dp(28), dp(24))
        }
        galleryThumb = ImageView(this).apply {
            scaleType = ImageView.ScaleType.CENTER_CROP; setBackgroundColor(0xff303030.toInt()); clipToOutline = true
            contentDescription = "Open latest capture"; setOnClickListener { openGallery() }
        }
        bottom.addView(galleryThumb, LinearLayout.LayoutParams(dp(48), dp(48)))
        val spacer = View(this); bottom.addView(spacer, LinearLayout.LayoutParams(0, 1, 1f))
        shutter = FrameLayout(this).apply { contentDescription = "Shutter"; setOnClickListener { onShutter() } }
        shutterOuter = View(this).apply { background = CircleDrawable(Color.WHITE) }
        shutterInner = View(this).apply { background = CircleDrawable(Color.WHITE, 0) }
        shutter.addView(shutterOuter, FrameLayout.LayoutParams(dp(72), dp(72), Gravity.CENTER))
        shutter.addView(shutterInner, FrameLayout.LayoutParams(dp(58), dp(58), Gravity.CENTER))
        bottom.addView(shutter, LinearLayout.LayoutParams(dp(82), dp(82)))
        val spacer2 = View(this); bottom.addView(spacer2, LinearLayout.LayoutParams(0, 1, 1f))
        val flip = iconButton("flip", "Switch camera") {
            it.animate().rotationBy(180f).setDuration(240).start()
            frontFacing = !frontFacing
            selectedLens = if (frontFacing) lenses.firstOrNull { l -> l.facing == CameraCharacteristics.LENS_FACING_FRONT }
                else rearLenses.firstOrNull()
            bindUseCases()
            rebuildZoomStrip()
        }
        bottom.addView(flip, LinearLayout.LayoutParams(dp(52), dp(52)))
        root.addView(bottom, FrameLayout.LayoutParams(-1, dp(104), Gravity.BOTTOM))
        setContentView(root)
        updateShutterStyle()
        buildTopBar()
        rebuildModeStrip()
        rebuildZoomStrip()
        updateGalleryThumb()
        adjustPreviewAspect()
        installGestures()
        shutterSound = MediaActionSound().also { it.load(MediaActionSound.SHUTTER_CLICK) }
    }

    private fun buildTopBar() {
        topBar.removeAllViews()
        topBar.addView(iconButton("settings", "Settings") { showSettings() }, LinearLayout.LayoutParams(dp(48), dp(48)))
        val spacer = View(this); topBar.addView(spacer, LinearLayout.LayoutParams(0, 1, 1f))
        topBar.addView(iconButton("flash", "Flash: ${flash.name.lowercase()}") { cycleFlash() }, LinearLayout.LayoutParams(dp(48), dp(48)))
        topBar.addView(iconButton("timer", "Timer: ${if (timerSeconds == 0) "Off" else "${timerSeconds}s"}") { cycleTimer() }, LinearLayout.LayoutParams(dp(48), dp(48)))
        topBar.addView(iconButton("ratio", "Aspect ratio $aspect") { cycleAspect() }, LinearLayout.LayoutParams(dp(48), dp(48)))
        if (mode == Mode.VIDEO) {
            val q = textButton(if (selectedQuality == Quality.UHD) "4K" else "FHD") {
                selectedQuality = if (selectedQuality == Quality.UHD) Quality.FHD else if (Quality.UHD in supportedVideoQualities()) Quality.UHD else Quality.FHD
                bindUseCases(); buildTopBar()
            }
            topBar.addView(q, LinearLayout.LayoutParams(dp(52), dp(42)))
            if (supports60Fps()) {
                val fps = textButton("${selectedFps}") { selectedFps = if (selectedFps == 30) 60 else 30; bindUseCases(); buildTopBar() }
                fps.contentDescription = "Video frame rate ${selectedFps} frames per second"
                topBar.addView(fps, LinearLayout.LayoutParams(dp(46), dp(42)))
            }
        }
    }

    private fun rebuildModeStrip() {
        modeStrip.removeAllViews()
        val choices = mutableListOf(Mode.PHOTO)
        if (portraitAvailable) choices.add(0, Mode.PORTRAIT)
        choices += Mode.VIDEO
        choices += Mode.MORE
        choices.forEach { item ->
            val title = when (item) { Mode.PHOTO -> "PHOTO"; Mode.VIDEO -> "VIDEO"; Mode.PORTRAIT -> "PORTRAIT"; Mode.MORE -> "MORE"; else -> item.name }
            val t = textButton(title) { if (item == Mode.MORE) showMoreModes() else selectMode(item) }
            t.setTextColor(if (mode == item) YELLOW else Color.WHITE)
            t.setTypeface(t.typeface, if (mode == item) android.graphics.Typeface.BOLD else android.graphics.Typeface.NORMAL)
            modeStrip.addView(t, LinearLayout.LayoutParams(-2, dp(44)).apply { marginStart = dp(18); marginEnd = dp(18) })
        }
    }

    private fun showMoreModes() {
        if (!nightAvailable) {
            Toast.makeText(this, "No additional modes are supported by this camera", Toast.LENGTH_SHORT).show()
            return
        }
        android.app.AlertDialog.Builder(this).setTitle("More modes")
            .setItems(arrayOf("Night")) { _, _ -> selectMode(Mode.NIGHT) }.show()
    }

    private fun selectMode(newMode: Mode) {
        val extensionMode = when (newMode) { Mode.PORTRAIT -> ExtensionMode.BOKEH; Mode.NIGHT -> ExtensionMode.NIGHT; else -> null }
        if (extensionMode != null) {
            frontFacing = false
            val manager = extensions
            if (manager?.isExtensionAvailable(selectedLens?.let { selectorFor(it) } ?: CameraSelector.DEFAULT_BACK_CAMERA, extensionMode) != true) {
                selectedLens = rearLenses.firstOrNull { manager?.isExtensionAvailable(selectorFor(it), extensionMode) == true }
            }
            if (selectedLens == null || manager?.isExtensionAvailable(selectedLens?.let { selectorFor(it) } ?: CameraSelector.DEFAULT_BACK_CAMERA, extensionMode) != true) {
                Toast.makeText(this, "This mode is not available on the current camera", Toast.LENGTH_SHORT).show()
                return
            }
        }
        if (mode == Mode.VIDEO && newMode != Mode.VIDEO && recording != null) stopRecording()
        mode = newMode
        updateShutterStyle()
        buildTopBar()
        rebuildModeStrip()
        bindUseCases()
    }

    private fun updateShutterStyle() {
        if (!::shutterInner.isInitialized) return
        if (mode == Mode.VIDEO) {
            shutterInner.layoutParams = FrameLayout.LayoutParams(dp(30), dp(30), Gravity.CENTER)
            shutterInner.background = CircleDrawable(0xffe3342f.toInt())
            shutterOuter.background = CircleDrawable(Color.WHITE, 0)
        } else {
            shutterInner.layoutParams = FrameLayout.LayoutParams(dp(58), dp(58), Gravity.CENTER)
            shutterInner.background = CircleDrawable(Color.WHITE, 0)
            shutterOuter.background = CircleDrawable(Color.WHITE)
        }
        shutterInner.requestLayout()
    }

    private fun rebuildZoomStrip() {
        if (!::zoomStrip.isInitialized) return
        zoomStrip.removeAllViews()
        val available = if (frontFacing) emptyList() else rearLenses
        if (available.isEmpty()) return
        val baseline = (available.sortedBy { it.focal }.getOrNull(available.size / 2)?.focal ?: 1f).coerceAtLeast(0.1f)
        available.forEach { lens ->
            val multiplier = (lens.focal / baseline)
            val label = if (lens.id == selectedLens?.id) "1×" else formatZoom(multiplier)
            val b = textButton(label) {
                frontFacing = false
                selectedLens = lens
                bindUseCases()
                rebuildZoomStrip()
            }
            b.setTextColor(if (lens.id == selectedLens?.id) YELLOW else Color.WHITE)
            b.setBackgroundColor(if (lens.id == selectedLens?.id) 0x55333333 else Color.TRANSPARENT)
            zoomStrip.addView(b, LinearLayout.LayoutParams(dp(54), dp(36)).apply { marginStart = dp(4); marginEnd = dp(4) })
        }
    }

    private fun startCameraProvider() {
        val future = ProcessCameraProvider.getInstance(this)
        future.addListener({
            try {
                provider = future.get()
                enumerateLenses()
                val extFuture = ExtensionsManager.getInstanceAsync(this, provider!!)
                extFuture.addListener({
                    try {
                        extensions = extFuture.get()
                        portraitAvailable = rearLenses.any { extensions?.isExtensionAvailable(selectorFor(it), ExtensionMode.BOKEH) == true }
                        nightAvailable = rearLenses.any { extensions?.isExtensionAvailable(selectorFor(it), ExtensionMode.NIGHT) == true }
                    } catch (_: Exception) { portraitAvailable = false; nightAvailable = false }
                    rebuildModeStrip()
                    bindUseCases()
                }, ContextCompat.getMainExecutor(this))
            } catch (e: Exception) {
                Toast.makeText(this, "Camera unavailable: ${e.message}", Toast.LENGTH_LONG).show()
            }
        }, ContextCompat.getMainExecutor(this))
    }

    private fun enumerateLenses() {
        val p = provider ?: return
        lenses.clear()
        for (info in p.availableCameraInfos) {
            try {
                val c2 = Camera2CameraInfo.from(info)
                val facing = c2.getCameraCharacteristic(CameraCharacteristics.LENS_FACING) ?: continue
                val focal = c2.getCameraCharacteristic(CameraCharacteristics.LENS_INFO_AVAILABLE_FOCAL_LENGTHS)?.minOrNull() ?: 4.0f
                val size = c2.getCameraCharacteristic(CameraCharacteristics.SENSOR_INFO_PHYSICAL_SIZE)
                val id = c2.cameraId
                lenses += Lens(info, id, facing, focal, if (facing == CameraCharacteristics.LENS_FACING_FRONT) "Front" else "Rear")
                android.util.Log.i("HotdoggCamera", "camera id=$id facing=$facing focal=${focal}mm sensor=${size?.width}x${size?.height}mm")
            } catch (e: Exception) {
                android.util.Log.w("HotdoggCamera", "Skipping camera info: ${e.message}")
            }
        }
        rearLenses = lenses.filter { it.facing == CameraCharacteristics.LENS_FACING_BACK }.sortedBy { it.focal }.toMutableList()
        selectedLens = if (captureIntent == MediaStore.ACTION_VIDEO_CAPTURE) rearLenses.firstOrNull() else rearLenses.firstOrNull()
        frontFacing = false
        rebuildZoomStrip()
    }

    private fun selectorFor(lens: Lens): CameraSelector = CameraSelector.Builder()
        .addCameraFilter(CameraFilter { cameraInfos -> cameraInfos.filter { Camera2CameraInfo.from(it).cameraId == lens.id } })
        .build()

    private fun activeSelector(): CameraSelector {
        val lens = selectedLens ?: return if (frontFacing) CameraSelector.DEFAULT_FRONT_CAMERA else CameraSelector.DEFAULT_BACK_CAMERA
        val base = selectorFor(lens)
        val ext = extensions
        return when (mode) {
            Mode.PORTRAIT -> if (ext?.isExtensionAvailable(base, ExtensionMode.BOKEH) == true) ext.getExtensionEnabledCameraSelector(base, ExtensionMode.BOKEH) else base
            Mode.NIGHT -> if (ext?.isExtensionAvailable(base, ExtensionMode.NIGHT) == true) ext.getExtensionEnabledCameraSelector(base, ExtensionMode.NIGHT) else base
            else -> base
        }
    }

    private fun bindUseCases() {
        val p = provider ?: return
        if (ContextCompat.checkSelfPermission(this, Manifest.permission.CAMERA) != PackageManager.PERMISSION_GRANTED) return
        try {
            p.unbindAll()
            val ar = if (aspect == "9:16") AspectRatio.RATIO_16_9 else AspectRatio.RATIO_4_3
            photoRatio = ar
            val selector = ResolutionSelector.Builder()
                .setAspectRatioStrategy(if (ar == AspectRatio.RATIO_16_9) AspectRatioStrategy.RATIO_16_9_FALLBACK_AUTO_STRATEGY else AspectRatioStrategy.RATIO_4_3_FALLBACK_AUTO_STRATEGY)
                .build()
            val cameraSelector = activeSelector()
            val previewBuilder = Preview.Builder().setResolutionSelector(selector)
            if (mode == Mode.VIDEO) {
                val target = if (selectedFps == 60 && supports60Fps()) Range(60, 60) else Range(30, 30)
                Camera2Interop.Extender(previewBuilder).setCaptureRequestOption(CaptureRequest.CONTROL_AE_TARGET_FPS_RANGE, target)
            }
            val preview = previewBuilder.build().also { it.setSurfaceProvider(previewView.surfaceProvider) }
            capture = ImageCapture.Builder().setResolutionSelector(selector).setCaptureMode(ImageCapture.CAPTURE_MODE_MINIMIZE_LATENCY).build().also {
                it.flashMode = when (flash) { Flash.OFF -> ImageCapture.FLASH_MODE_OFF; Flash.AUTO -> ImageCapture.FLASH_MODE_AUTO; Flash.ON -> ImageCapture.FLASH_MODE_ON }
            }
            val supported = supportedVideoQualities()
            if (supported.isNotEmpty() && selectedQuality !in supported) selectedQuality = if (Quality.FHD in supported) Quality.FHD else supported.first()
            val useQuality = selectedQuality.takeIf { it in supported } ?: Quality.FHD
            val recorder = Recorder.Builder().setQualitySelector(
                QualitySelector.from(useQuality, FallbackStrategy.lowerQualityOrHigherThan(useQuality))
            ).build()
            videoCapture = VideoCapture.withOutput(recorder)
            if (qrEnabled && mode != Mode.PORTRAIT && mode != Mode.NIGHT) {
                analyzer = ImageAnalysis.Builder().setResolutionSelector(selector).setBackpressureStrategy(ImageAnalysis.STRATEGY_KEEP_ONLY_LATEST).build().also { ia ->
                    ia.setAnalyzer(cameraExecutor) { proxy -> scanQr(proxy) }
                }
            } else {
                analyzer?.clearAnalyzer(); analyzer = null
                if (!qrEnabled) { barcodeScanner?.close(); barcodeScanner = null }
            }
            val group = UseCaseGroup.Builder().addUseCase(preview).addUseCase(capture!!)
            if (mode == Mode.VIDEO) group.addUseCase(videoCapture!!)
            if (analyzer != null) group.addUseCase(analyzer!!)
            currentCamera = p.bindToLifecycle(this, cameraSelector, group.build())
            if (mode == Mode.VIDEO && flash == Flash.ON) currentCamera?.cameraControl?.enableTorch(true)
            currentCamera?.cameraControl?.setLinearZoom(0f)
            adjustPreviewAspect()
        } catch (e: Exception) {
            android.util.Log.e("HotdoggCamera", "bind failed", e)
            Toast.makeText(this, "Could not open camera: ${e.message}", Toast.LENGTH_LONG).show()
        }
    }

    private fun scanQr(proxy: androidx.camera.core.ImageProxy) {
        val media = proxy.image
        if (media == null) { proxy.close(); return }
        if (barcodeScanner == null) {
            barcodeScanner = BarcodeScanning.getClient(BarcodeScannerOptions.Builder().setBarcodeFormats(Barcode.FORMAT_ALL_FORMATS).build())
        }
        val image = InputImage.fromMediaImage(media, proxy.imageInfo.rotationDegrees)
        barcodeScanner?.process(image)?.addOnSuccessListener { barcodes ->
            val value = barcodes.firstOrNull()?.rawValue
            if (!value.isNullOrBlank() && value != lastQrValue) {
                lastQrValue = value
                runOnUiThread { Toast.makeText(this, "QR: $value", Toast.LENGTH_LONG).show() }
            }
        }?.addOnCompleteListener { proxy.close() } ?: proxy.close()
    }

    private fun installGestures() {
        scaleDetector = ScaleGestureDetector(this, object : ScaleGestureDetector.SimpleOnScaleGestureListener() {
            override fun onScale(detector: ScaleGestureDetector): Boolean {
                scaleFactor *= detector.scaleFactor
                val state = currentCamera?.cameraInfo?.zoomState?.value ?: return true
                val next = (state.zoomRatio * detector.scaleFactor).coerceIn(state.minZoomRatio, state.maxZoomRatio)
                currentCamera?.cameraControl?.setZoomRatio(next)
                showZoomValue(next)
                return true
            }
        })
        var downX = 0f; var downY = 0f
        previewHost.setOnTouchListener { _, event ->
            scaleDetector?.onTouchEvent(event)
            when (event.actionMasked) {
                MotionEvent.ACTION_DOWN -> { downX = event.x; downY = event.y; true }
                MotionEvent.ACTION_UP -> {
                    val dx = event.x-downX; val dy=event.y-downY
                    if (kotlin.math.abs(dx) > dp(60) && kotlin.math.abs(dx) > kotlin.math.abs(dy)) {
                        val modes = listOf(Mode.PORTRAIT, Mode.PHOTO, Mode.VIDEO, Mode.MORE).filter { it != Mode.PORTRAIT || portraitAvailable }
                        val idx=modes.indexOf(mode).coerceAtLeast(0); selectMode(modes[(idx + if (dx < 0) 1 else modes.size-1) % modes.size])
                    } else if (kotlin.math.abs(dx) < dp(12) && kotlin.math.abs(dy) < dp(12)) focusAt(event.x, event.y)
                    true
                }
                else -> true
            }
        }
    }

    private fun focusAt(x: Float, y: Float) {
        val camera = currentCamera ?: return
        val factory: MeteringPointFactory = SurfaceOrientedMeteringPointFactory(previewView.width.toFloat(), previewView.height.toFloat())
        val point = factory.createPoint(x, y)
        camera.cameraControl.startFocusAndMetering(FocusMeteringAction.Builder(point, FocusMeteringAction.FLAG_AF or FocusMeteringAction.FLAG_AE).build())
        focusRing.x = x - focusRing.width/2f; focusRing.y = y - focusRing.height/2f
        focusRing.visibility = View.VISIBLE; focusRing.alpha=1f
        focusRing.animate().alpha(0f).setStartDelay(1300).setDuration(500).withEndAction { focusRing.visibility=View.GONE }.start()
        showExposureControl()
    }

    private fun showExposureControl() {
        val camera = currentCamera ?: return
        exposurePanel.removeAllViews()
        val range = camera.cameraInfo.exposureState.exposureCompensationRange
        if (range.lower >= range.upper) return
        val label = TextView(this).apply { text="EV"; setTextColor(Color.WHITE); gravity=Gravity.CENTER }
        val slider = SeekBar(this).apply {
            max=range.upper-range.lower
            progress=(camera.cameraInfo.exposureState.exposureCompensationIndex-range.lower).coerceIn(0,max)
            rotation=270f
            setOnSeekBarChangeListener(object: SeekBar.OnSeekBarChangeListener {
                override fun onProgressChanged(s: SeekBar?, p: Int, fromUser: Boolean) { if(fromUser) camera.cameraControl.setExposureCompensationIndex(range.lower+p) }
                override fun onStartTrackingTouch(s: SeekBar?) {}
                override fun onStopTrackingTouch(s: SeekBar?) {}
            })
        }
        exposurePanel.addView(label, LinearLayout.LayoutParams(-1, dp(28)))
        exposurePanel.addView(slider, LinearLayout.LayoutParams(dp(170), dp(42)))
        exposurePanel.visibility=View.VISIBLE
        mainHandler.postDelayed({ exposurePanel.visibility=View.GONE }, 5000)
    }

    private fun onShutter() {
        if (mode == Mode.VIDEO) {
            if (recording == null) startRecording() else stopRecording()
            return
        }
        val wait=timerSeconds
        if(wait>0) {
            countDown?.cancel()
            countDown=object:CountDownTimer(wait*1000L,1000L) {
                override fun onTick(ms:Long) { timerLabel.visibility=View.VISIBLE; timerLabel.text="${(ms+999)/1000}" }
                override fun onFinish() { timerLabel.visibility=View.GONE; takePhoto() }
            }.start()
        } else takePhoto()
    }

    private fun takePhoto() {
        val imageCapture=capture ?: return
        flashFeedback()
        playShutterSound()
        val stamp=timestamp()
        val external=requestedOutput
        if(external != null) {
            val metadata=ImageCapture.Metadata().apply { if(locationEnabled) location()?.let { this.location=it } }
            imageCapture.takePicture(ImageCapture.OutputFileOptions.Builder(contentResolver,external,ContentValues()).setMetadata(metadata).build(),ContextCompat.getMainExecutor(this),object:ImageCapture.OnImageSavedCallback {
                override fun onImageSaved(result:ImageCapture.OutputFileResults) { setResult(RESULT_OK,Intent().setData(external).addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION)); finish() }
                override fun onError(exception:ImageCaptureException) { setResult(RESULT_CANCELED); Toast.makeText(this@CameraActivity,"Capture failed: ${exception.message}",Toast.LENGTH_SHORT).show() }
            })
            return
        }
        val cv=ContentValues().apply { put(MediaStore.MediaColumns.DISPLAY_NAME,"$stamp.jpg"); put(MediaStore.MediaColumns.MIME_TYPE,"image/jpeg"); put(MediaStore.MediaColumns.RELATIVE_PATH,"DCIM/Camera"); put(MediaStore.MediaColumns.IS_PENDING,1) }
        val uri=contentResolver.insert(MediaStore.Images.Media.EXTERNAL_CONTENT_URI,cv) ?: run { Toast.makeText(this,"Could not create photo",Toast.LENGTH_SHORT).show(); return }
        val meta=ImageCapture.Metadata().apply { if(locationEnabled) location()?.let { this.location=it } }
        imageCapture.takePicture(ImageCapture.OutputFileOptions.Builder(contentResolver,uri,ContentValues()).setMetadata(meta).build(),ContextCompat.getMainExecutor(this),object:ImageCapture.OnImageSavedCallback {
            override fun onImageSaved(result:ImageCapture.OutputFileResults) {
                finishPending(uri); lastUri=uri; updateGalleryThumb()
                if(captureIntent==MediaStore.ACTION_IMAGE_CAPTURE) { setResult(RESULT_OK,Intent().setData(uri).addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION)); finish() }
            }
            override fun onError(exception:ImageCaptureException) { contentResolver.delete(uri,null,null); Toast.makeText(this@CameraActivity,"Capture failed: ${exception.message}",Toast.LENGTH_SHORT).show() }
        })
    }

    private fun startRecording() {
        val vc=videoCapture ?: return
        val stamp=timestamp()
        val cv=ContentValues().apply { put(MediaStore.MediaColumns.DISPLAY_NAME,"$stamp.mp4"); put(MediaStore.MediaColumns.MIME_TYPE,"video/mp4"); put(MediaStore.MediaColumns.RELATIVE_PATH,"DCIM/Camera"); put(MediaStore.MediaColumns.IS_PENDING,1) }
        val options=MediaStoreOutputOptions.Builder(contentResolver,MediaStore.Video.Media.EXTERNAL_CONTENT_URI).setContentValues(cv).build()
        var pending:PendingRecording=vc.output.prepareRecording(this,options)
        if(ContextCompat.checkSelfPermission(this,Manifest.permission.RECORD_AUDIO)==PackageManager.PERMISSION_GRANTED) pending=pending.withAudioEnabled()
        recording=pending.start(ContextCompat.getMainExecutor(this)) { event ->
            when(event) {
                is VideoRecordEvent.Start -> { videoStartedAt=System.currentTimeMillis(); timerLabel.visibility=View.VISIBLE; startVideoTimer(); updateShutterStyle() }
                is VideoRecordEvent.Finalize -> {
                    timerLabel.visibility=View.GONE; stopVideoTimer(); recording=null; updateShutterStyle()
                    if(!event.hasError()) { finishPending(event.outputResults.outputUri); lastUri=event.outputResults.outputUri; updateGalleryThumb() }
                    else Toast.makeText(this,"Video failed (${event.error})",Toast.LENGTH_LONG).show()
                    if(captureIntent==MediaStore.ACTION_VIDEO_CAPTURE && !event.hasError()) { setResult(RESULT_OK,Intent().setData(event.outputResults.outputUri).addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION)); finish() }
                }
            }
        }
    }

    private fun stopRecording() { recording?.stop(); recording=null }
    private fun startVideoTimer() {
        videoTimerTask=object:Runnable { override fun run() { if(recording==null) return; val sec=((System.currentTimeMillis()-videoStartedAt)/1000).toInt(); timerLabel.text="● ${String.format(Locale.US,"%02d:%02d",sec/60,sec%60)}"; mainHandler.postDelayed(this,1000) } }
        videoTimerTask?.run()
    }
    private fun stopVideoTimer() { videoTimerTask?.let { mainHandler.removeCallbacks(it) }; videoTimerTask=null }

    private fun finishPending(uri:Uri?) { if(uri==null)return; val cv=ContentValues().apply { put(MediaStore.MediaColumns.IS_PENDING,0) }; contentResolver.update(uri,cv,null,null) }
    private fun location(): Location? {
        if(ContextCompat.checkSelfPermission(this,Manifest.permission.ACCESS_FINE_LOCATION)!=PackageManager.PERMISSION_GRANTED) return null
        val lm=getSystemService(LOCATION_SERVICE) as LocationManager
        return try { lm.getLastKnownLocation(LocationManager.GPS_PROVIDER) ?: lm.getLastKnownLocation(LocationManager.NETWORK_PROVIDER) } catch(_:SecurityException) { null }
    }

    private fun openGallery() {
        val uri=lastUri ?: queryLatestMedia() ?: run { Toast.makeText(this,"No captures yet",Toast.LENGTH_SHORT).show(); return }
        val mime=contentResolver.getType(uri) ?: "image/*"
        val intent=Intent(Intent.ACTION_VIEW).setDataAndType(uri,mime).addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION)
        try { startActivity(intent) } catch(_:Exception) { Toast.makeText(this,"No gallery app available",Toast.LENGTH_SHORT).show() }
    }

    private fun queryLatestMedia():Uri? {
        val collection=MediaStore.Files.getContentUri("external")
        val projection=arrayOf(MediaStore.Files.FileColumns._ID,MediaStore.Files.FileColumns.MEDIA_TYPE)
        val selection="${MediaStore.Files.FileColumns.MEDIA_TYPE}=? OR ${MediaStore.Files.FileColumns.MEDIA_TYPE}=?"
        val args=arrayOf(MediaStore.Files.FileColumns.MEDIA_TYPE_IMAGE.toString(),MediaStore.Files.FileColumns.MEDIA_TYPE_VIDEO.toString())
        return contentResolver.query(collection,projection,selection,args,"${MediaStore.Files.FileColumns.DATE_ADDED} DESC")?.use { c ->
            if(c.moveToFirst()) ContentUris.withAppendedId(collection,c.getLong(0)) else null
        }
    }

    private fun updateGalleryThumb() {
        val uri=lastUri ?: queryLatestMedia() ?: return
        lastUri=uri
        try { galleryThumb.setImageURI(uri) } catch(_:Exception) { galleryThumb.setImageDrawable(null) }
    }

    private fun cycleFlash() {
        flash=when(flash){Flash.OFF->Flash.AUTO;Flash.AUTO->Flash.ON;Flash.ON->Flash.OFF}
        capture?.flashMode=when(flash){Flash.OFF->ImageCapture.FLASH_MODE_OFF;Flash.AUTO->ImageCapture.FLASH_MODE_AUTO;Flash.ON->ImageCapture.FLASH_MODE_ON}
        if(mode==Mode.VIDEO) currentCamera?.cameraControl?.enableTorch(flash==Flash.ON)
        buildTopBar()
    }
    private fun cycleTimer(){timerSeconds=when(timerSeconds){0->3;3->10;else->0};buildTopBar()}
    private fun cycleAspect(){aspect=when(aspect){"3:4"->"9:16";"9:16"->"1:1";"1:1"->"Full";else->"3:4"};prefs().edit().putString("aspect",aspect).apply();bindUseCases();buildTopBar();adjustPreviewAspect()}
    private fun adjustPreviewAspect() {
        if(!::previewHost.isInitialized) return
        root.post {
            val w=root.width; val h=root.height
            if(w==0||h==0)return@post
            val targetH=when(aspect){"1:1"->w;"9:16"->(w*16f/9f).toInt();"Full"->h;else->(w*4f/3f).toInt()}
            val available=h-dp(130)
            val chosen=if(aspect=="Full")h else min(targetH,available)
            previewHost.layoutParams=FrameLayout.LayoutParams(-1,chosen,Gravity.TOP or Gravity.CENTER_HORIZONTAL).apply { topMargin=(h-chosen)/2 }
        }
    }

    private fun showZoomValue(ratio:Float) {
        zoomFloat.text=String.format(Locale.US,"%.1f×",ratio)
        zoomFloat.visibility=View.VISIBLE; zoomFloat.animate().cancel(); zoomFloat.alpha=1f
        mainHandler.postDelayed({ zoomFloat.animate().alpha(0f).setDuration(250).withEndAction { zoomFloat.visibility=View.GONE }.start() },850)
    }

    private fun flashFeedback() {
        val dim=View(this).apply { setBackgroundColor(Color.WHITE); alpha=0f }
        root.addView(dim,FrameLayout.LayoutParams(-1,-1))
        dim.animate().alpha(0.55f).setDuration(45).withEndAction { dim.animate().alpha(0f).setDuration(90).withEndAction { root.removeView(dim) }.start() }.start()
    }

    private fun playShutterSound() {
        val audio=getSystemService(AUDIO_SERVICE) as AudioManager
        if(soundEnabled && audio.ringerMode==AudioManager.RINGER_MODE_NORMAL) shutterSound?.play(MediaActionSound.SHUTTER_CLICK)
    }

    private fun showSettings() {
        if(settingsPanel!=null)return
        val panel=LinearLayout(this).apply { orientation=LinearLayout.VERTICAL; setBackgroundColor(0xff101010.toInt()); setPadding(dp(22),dp(50),dp(22),dp(24)) }
        val title=TextView(this).apply { text="Camera settings"; setTextColor(Color.WHITE); textSize=30f; setPadding(0,dp(4),0,dp(22)) }
        panel.addView(title)
        val scroll=android.widget.ScrollView(this)
        val list=LinearLayout(this).apply { orientation=LinearLayout.VERTICAL }
        fun group(label:String, value:String, action:()->Unit) {
            val card=LinearLayout(this).apply { orientation=LinearLayout.VERTICAL; setPadding(dp(18),dp(15),dp(18),dp(15)); setBackground(RoundRect(0xff202020.toInt(),dp(20).toFloat())); setOnClickListener { action() } }
            card.addView(TextView(this).apply { text=label;setTextColor(Color.WHITE);textSize=16f })
            card.addView(TextView(this).apply { text=value;setTextColor(0xffbdbdbd.toInt());textSize=13f;setPadding(0,dp(5),0,0) })
            list.addView(card,LinearLayout.LayoutParams(-1,-2).apply { bottomMargin=dp(12) })
        }
        group("Save location",if(locationEnabled)"On" else "Off") {
            if(locationEnabled){locationEnabled=false;prefs().edit().putBoolean("location",false).apply();refreshSettings()}
            else if(ContextCompat.checkSelfPermission(this,Manifest.permission.ACCESS_FINE_LOCATION)==PackageManager.PERMISSION_GRANTED){locationEnabled=true;prefs().edit().putBoolean("location",true).apply();refreshSettings()}
            else locationPermissionLauncher.launch(Manifest.permission.ACCESS_FINE_LOCATION)
        }
        group("Grid lines",if(gridEnabled)"On" else "Off"){gridEnabled=!gridEnabled;gridOverlay.visibility=if(gridEnabled)View.VISIBLE else View.GONE;prefs().edit().putBoolean("grid",gridEnabled).apply();refreshSettings()}
        group("Shutter sound",if(soundEnabled)"On" else "Off"){soundEnabled=!soundEnabled;prefs().edit().putBoolean("sound",soundEnabled).apply();refreshSettings()}
        group("QR code scanning",if(qrEnabled)"On · offline barcode detection" else "Off"){qrEnabled=!qrEnabled;prefs().edit().putBoolean("qr",qrEnabled).apply();bindUseCases();refreshSettings()}
        group("Volume key",volumeAction){volumeAction=when(volumeAction){"shutter"->"zoom";"zoom"->"volume";else->"shutter"};prefs().edit().putString("volume",volumeAction).apply();refreshSettings()}
        group("Video resolution",if(selectedQuality==Quality.UHD)"4K" else "1080p"){
            selectedQuality=if(selectedQuality==Quality.UHD)Quality.FHD else if(Quality.UHD in supportedVideoQualities())Quality.UHD else Quality.FHD
            bindUseCases();refreshSettings()
        }
        list.setPadding(0,0,0,dp(14));scroll.addView(list);panel.addView(scroll,LinearLayout.LayoutParams(-1,0,1f))
        val done=textButton("Done") { closeSettings() }.apply { setTextColor(YELLOW);textSize=17f;gravity=Gravity.END or Gravity.CENTER_VERTICAL }
        panel.addView(done,LinearLayout.LayoutParams(-1,dp(52)))
        settingsPanel=panel
        root.addView(panel,FrameLayout.LayoutParams(-1,-1))
    }
    private fun closeSettings(){settingsPanel?.let{root.removeView(it)};settingsPanel=null}
    private fun refreshSettings(){closeSettings();showSettings()}

    private fun iconButton(icon:String, description:String, action:(View)->Unit):View = FrameLayout(this).apply {
        contentDescription=description; isClickable=true; isFocusable=true
        addView(GlyphIcon(this@CameraActivity,icon),FrameLayout.LayoutParams(dp(25),dp(25),Gravity.CENTER))
        setOnClickListener{action(this)}
    }
    private fun textButton(text:String, action:()->Unit)=TextView(this).apply {
        this.text=text;setTextColor(Color.WHITE);textSize=14f;gravity=Gravity.CENTER;isClickable=true;isFocusable=true
        setPadding(dp(8),0,dp(8),0);setOnClickListener{action()}
    }
    private fun timestamp()=SimpleDateFormat("yyyyMMdd_HHmmss",Locale.US).format(Date())
    private fun formatZoom(v:Float)=if(v<1f)String.format(Locale.US,"%.1f",v) else String.format(Locale.US,"%.0f",v)
    private fun dp(v:Int)= (v*resources.displayMetrics.density+0.5f).toInt()
    private fun selectQuality(q:Quality){selectedQuality=q;bindUseCases()}
    private fun supports60Fps():Boolean {
        val lens=selectedLens ?: return false
        val ranges=try { Camera2CameraInfo.from(lens.info).getCameraCharacteristic(CameraCharacteristics.CONTROL_AE_AVAILABLE_TARGET_FPS_RANGES) } catch(_:Exception) { null }
        return ranges?.any { it.upper >= 60 } == true
    }
    private fun supportedVideoQualities():List<Quality> {
        val lens=selectedLens ?: return emptyList()
        return try { Recorder.getVideoCapabilities(lens.info).getSupportedQualities(DynamicRange.SDR) } catch(_:Exception) { emptyList() }
    }

    override fun onKeyDown(keyCode:Int,event:KeyEvent?):Boolean {
        if(keyCode==android.view.KeyEvent.KEYCODE_VOLUME_UP||keyCode==android.view.KeyEvent.KEYCODE_VOLUME_DOWN){
            when(volumeAction){"shutter"->onShutter();"zoom"->{val state=currentCamera?.cameraInfo?.zoomState?.value;if(state!=null){val r=if(keyCode==android.view.KeyEvent.KEYCODE_VOLUME_UP)state.zoomRatio*1.15f else state.zoomRatio/1.15f;currentCamera?.cameraControl?.setZoomRatio(r.coerceIn(state.minZoomRatio,state.maxZoomRatio));showZoomValue(r)}};else->return super.onKeyDown(keyCode,event)}
            return true
        }
        return super.onKeyDown(keyCode,event)
    }

    @Deprecated("Deprecated in Android")
    override fun onBackPressed(){if(settingsPanel!=null)closeSettings() else super.onBackPressed()}
    override fun onDestroy(){countDown?.cancel();stopRecording();cameraExecutor.shutdown();barcodeScanner?.close();shutterSound?.release();super.onDestroy()}

    companion object { private const val YELLOW=0xffffd54f.toInt() }
}

private class CircleDrawable(private val color:Int, private val inset:Int=0): android.graphics.drawable.Drawable(){
    private val p=Paint(Paint.ANTI_ALIAS_FLAG).apply{style=Paint.Style.FILL}
    override fun draw(c:Canvas){p.color=color;val b=bounds;val i=inset.toFloat();val r=RectF(b.left+i,b.top+i,b.right-i,b.bottom-i);c.drawOval(r,p)}
    override fun setAlpha(alpha:Int){p.alpha=alpha}
    override fun setColorFilter(filter:android.graphics.ColorFilter?){p.colorFilter=filter}
    override fun getOpacity()=android.graphics.PixelFormat.TRANSLUCENT
}
private class RoundRect(color:Int,radius:Float):android.graphics.drawable.GradientDrawable(){init{setColor(color);cornerRadius=radius}}

private class FocusRing(context:Context):View(context){
    private val p=Paint(Paint.ANTI_ALIAS_FLAG).apply{color=0xffffd54f.toInt();style=Paint.Style.STROKE;strokeWidth=3f}
    override fun onDraw(c:Canvas){super.onDraw(c);val d=width.coerceAtMost(height)*.78f;c.drawCircle(width/2f,height/2f,d/2,p);c.drawLine(width/2f-d*.16f,height/2f,width/2f+d*.16f,height/2f,p);c.drawLine(width/2f,height/2f-d*.16f,width/2f,height/2f+d*.16f,p)}
}

private class GridOverlay(context:Context):View(context){
    private val p=Paint(Paint.ANTI_ALIAS_FLAG).apply{color=0x66ffffff;strokeWidth=1f}
    override fun onDraw(c:Canvas){super.onDraw(c);for(i in 1..2){val x=width*i/3f;val y=height*i/3f;c.drawLine(x,0f,x,height.toFloat(),p);c.drawLine(0f,y,width.toFloat(),y,p)}}
}

private class GlyphIcon(context:Context,private val glyph:String):View(context){
    private val p=Paint(Paint.ANTI_ALIAS_FLAG).apply{color=Color.WHITE;style=Paint.Style.STROKE;strokeWidth=2.1f;strokeCap=Paint.Cap.ROUND;strokeJoin=Paint.Join.ROUND}
    override fun onDraw(canvas:Canvas){
        val c=canvas;val s=min(width,height).toFloat();val ox=(width-s)/2;val oy=(height-s)/2;c.save();c.translate(ox,oy);c.scale(s/24f,s/24f)
        when(glyph){
            "settings"->{c.drawCircle(12f,12f,7.2f,p);c.drawCircle(12f,12f,2.6f,p);for(i in 0..7){c.save();c.rotate(i*45f,12f,12f);c.drawLine(12f,1.5f,12f,4.2f,p);c.restore()}}
            "flash"->{val path=Path().apply{moveTo(13.3f,1.8f);lineTo(5.4f,13.1f);lineTo(10.7f,13.1f);lineTo(9.9f,22.2f);lineTo(18.6f,9.9f);lineTo(13.1f,9.9f);close()};c.drawPath(path,p)}
            "timer"->{c.drawCircle(12f,13f,8f,p);c.drawLine(12f,13f,12f,8f,p);c.drawLine(9f,2.3f,15f,2.3f,p);c.drawLine(12f,2.3f,12f,4.7f,p)}
            "ratio"->{c.drawRect(3f,4f,21f,20f,p);c.drawLine(7f,16f,17f,8f,p);c.drawCircle(7f,16f,1f,p);c.drawCircle(17f,8f,1f,p)}
            "flip"->{c.drawArc(3f,5f,20f,21f,210f,220f,false,p);c.drawLine(3.2f,5.4f,3f,10f,p);c.drawLine(3.2f,5.4f,8f,5.7f,p);c.drawArc(4f,3f,21f,19f,30f,220f,false,p);c.drawLine(20.8f,18.5f,16f,18f,p);c.drawLine(20.8f,18.5f,21f,14f,p)}
            else->{c.drawRect(3f,5f,21f,19f,p);c.drawCircle(8f,10f,1.5f,p);c.drawLine(4f,17f,10f,12f,p);c.drawLine(10f,12f,14f,16f,p);c.drawLine(14f,16f,17f,13f,p);c.drawLine(17f,13f,20f,16f,p)}
        };c.restore()
    }
}
