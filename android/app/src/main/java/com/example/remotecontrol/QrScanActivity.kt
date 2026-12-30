package com.example.remotecontrol

import android.Manifest
import android.app.Activity
import android.content.Context
import android.content.Intent
import android.content.pm.ApplicationInfo
import android.content.pm.PackageManager
import android.graphics.Canvas
import android.graphics.Color
import android.graphics.ImageFormat
import android.graphics.Paint
import android.hardware.camera2.CameraCaptureSession
import android.hardware.camera2.CameraCharacteristics
import android.hardware.camera2.CameraDevice
import android.hardware.camera2.CameraManager
import android.hardware.camera2.CaptureRequest
import android.media.ImageReader
import android.os.Bundle
import android.os.Handler
import android.os.HandlerThread
import android.util.Size
import android.view.Gravity
import android.view.Surface
import android.view.SurfaceHolder
import android.view.SurfaceView
import android.view.View
import android.view.WindowManager
import android.widget.Button
import android.widget.FrameLayout
import android.widget.LinearLayout
import android.widget.TextView

/**
 * Camera scanner for the host QR pairing code. Uses the platform Camera2 API
 * and the pure-Kotlin QrDecoder; no third-party libraries. On success it
 * returns the decoded text in the "payload" intent extra.
 */
class QrScanActivity : Activity(), SurfaceHolder.Callback {
    private lateinit var previewView: SurfaceView
    private lateinit var statusText: TextView
    private var cameraDevice: CameraDevice? = null
    private var captureSession: CameraCaptureSession? = null
    private var imageReader: ImageReader? = null
    private var backgroundThread: HandlerThread? = null
    private var backgroundHandler: Handler? = null
    private var surfaceReady = false
    private var started = false
    private var frameSize = Size(1280, 720)
    private var cameraId: String? = null
    private var torchAvailable = false
    private var torchOn = false
    private var previewRequest: CaptureRequest.Builder? = null
    private lateinit var torchButton: Button
    private lateinit var viewfinder: ViewfinderView

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        // The QR code holds the pairing secret. Block screenshots and the
        // recents preview in release builds, like the main screen.
        if ((applicationInfo.flags and ApplicationInfo.FLAG_DEBUGGABLE) == 0) {
            window.addFlags(WindowManager.LayoutParams.FLAG_SECURE)
        }
        previewView = SurfaceView(this)
        statusText = TextView(this).apply {
            text = "Point the phone at the QR code on the laptop screen."
            setTextColor(Color.WHITE)
            setBackgroundColor(0xB3000000.toInt())
            textSize = 15f
            setPadding(16, 16, 16, 16)
            gravity = Gravity.CENTER
        }
        viewfinder = ViewfinderView(this)
        torchButton = Button(this).apply {
            text = "Torch on"
            isEnabled = false
            setOnClickListener { toggleTorch() }
        }
        val cancel = Button(this).apply {
            text = "Cancel"
            setOnClickListener { finish() }
        }
        val buttons = LinearLayout(this).apply {
            orientation = LinearLayout.HORIZONTAL
            setPadding(24, 24, 24, 24)
            addView(torchButton)
            addView(cancel)
        }
        val root = FrameLayout(this).apply {
            setBackgroundColor(Color.BLACK)
            addView(previewView, FrameLayout.LayoutParams(
                FrameLayout.LayoutParams.MATCH_PARENT,
                FrameLayout.LayoutParams.MATCH_PARENT,
            ))
            addView(viewfinder, FrameLayout.LayoutParams(
                FrameLayout.LayoutParams.MATCH_PARENT,
                FrameLayout.LayoutParams.MATCH_PARENT,
            ))
            addView(statusText, FrameLayout.LayoutParams(
                FrameLayout.LayoutParams.MATCH_PARENT,
                FrameLayout.LayoutParams.WRAP_CONTENT,
                Gravity.TOP,
            ))
            addView(buttons, FrameLayout.LayoutParams(
                FrameLayout.LayoutParams.WRAP_CONTENT,
                FrameLayout.LayoutParams.WRAP_CONTENT,
                Gravity.BOTTOM or Gravity.CENTER_HORIZONTAL,
            ))
        }
        setContentView(root)
        previewView.holder.addCallback(this)
        if (checkSelfPermission(Manifest.permission.CAMERA) != PackageManager.PERMISSION_GRANTED) {
            requestPermissions(arrayOf(Manifest.permission.CAMERA), 21)
        }
    }

    override fun onRequestPermissionsResult(
        requestCode: Int,
        permissions: Array<out String>,
        grantResults: IntArray,
    ) {
        super.onRequestPermissionsResult(requestCode, permissions, grantResults)
        if (requestCode == 21) {
            if (grantResults.isNotEmpty() && grantResults[0] == PackageManager.PERMISSION_GRANTED) {
                maybeStartCamera()
            } else {
                statusText.text = "Camera permission is needed to scan the QR code. " +
                    "You can still type the laptop details by hand."
                statusText.postDelayed({ finish() }, 2500)
            }
        }
    }

    override fun onResume() {
        super.onResume()
        startBackground()
        maybeStartCamera()
    }

    override fun onPause() {
        super.onPause()
        turnTorchOff()
        stopCamera()
        stopBackground()
    }

    private fun startBackground() {
        if (backgroundThread != null) return
        val t = HandlerThread("rc-qr").also { it.start() }
        backgroundThread = t
        backgroundHandler = Handler(t.looper)
    }

    private fun stopBackground() {
        backgroundThread?.quitSafely()
        try {
            backgroundThread?.join(500)
        } catch (_: InterruptedException) {
        }
        backgroundThread = null
        backgroundHandler = null
    }

    override fun surfaceCreated(holder: SurfaceHolder) {
        surfaceReady = true
        maybeStartCamera()
    }

    override fun surfaceChanged(holder: SurfaceHolder, format: Int, width: Int, height: Int) {}

    override fun surfaceDestroyed(holder: SurfaceHolder) {
        surfaceReady = false
    }

    private fun maybeStartCamera() {
        if (started || !surfaceReady) return
        if (!::previewView.isInitialized) return
        if (checkSelfPermission(Manifest.permission.CAMERA) != PackageManager.PERMISSION_GRANTED) return
        if (previewView.holder.surface?.isValid != true) return
        started = true
        startBackground()
        try {
            openCamera()
        } catch (e: Exception) {
            started = false
            statusText.text = "Could not open the camera: ${e.message}"
        }
    }

    private fun openCamera() {
        val manager = getSystemService(Context.CAMERA_SERVICE) as CameraManager
        var backId: String? = null
        var flash = false
        for (id in manager.cameraIdList) {
            val ch = manager.getCameraCharacteristics(id)
            if (ch.get(CameraCharacteristics.LENS_FACING) == CameraCharacteristics.LENS_FACING_BACK) {
                backId = id
                flash = ch.get(CameraCharacteristics.FLASH_INFO_AVAILABLE) == true
                val map = ch.get(CameraCharacteristics.SCALER_STREAM_CONFIGURATION_MAP)
                val sizes = map?.getOutputSizes(ImageFormat.YUV_420_888)
                frameSize = chooseSize(sizes) ?: Size(1280, 720)
                break
            }
        }
        if (backId == null) {
            statusText.text = "No back camera found on this phone."
            return
        }
        cameraId = backId
        torchAvailable = flash
        if (!torchAvailable) torchButton.text = "No flash"
        val id = backId
        val reader = ImageReader.newInstance(
            frameSize.width, frameSize.height, ImageFormat.YUV_420_888, 2,
        )
        imageReader = reader
        // The listener runs on one HandlerThread, so frames are handled one
        // at a time and need no compare-and-set guard.
        reader.setOnImageAvailableListener({ r ->
            val image = r.acquireLatestImage() ?: return@setOnImageAvailableListener
            try {
                val luma = lumaFrom(image)
                val text = QrDecoder.decodeLuma(luma, image.width, image.height)
                if (text != null) {
                    val pairing = parseQrPairing(text)
                    if (pairing != null) {
                        runOnUiThread { finishWith(pairing) }
                    } else {
                        runOnUiThread {
                            if (!isFinishing) statusText.text = "That QR code is not a pairing code for this app. Still scanning..."
                        }
                    }
                }
            } finally {
                image.close()
            }
        }, backgroundHandler)
        manager.openCamera(id, object : CameraDevice.StateCallback() {
            override fun onOpened(camera: CameraDevice) {
                cameraDevice = camera
                try {
                    createSession(camera)
                } catch (e: Exception) {
                    runOnUiThread { statusText.text = "Camera session failed: ${e.message}" }
                }
            }

            override fun onDisconnected(camera: CameraDevice) {
                camera.close()
                cameraDevice = null
            }

            override fun onError(camera: CameraDevice, error: Int) {
                camera.close()
                cameraDevice = null
                runOnUiThread { statusText.text = "Camera error $error." }
            }
        }, backgroundHandler)
    }

    private fun chooseSize(sizes: Array<out Size>?): Size? {
        if (sizes == null) return null
        val usable = sizes.filter { it.width <= 1280 && it.height <= 720 && it.width >= 320 }
        return (usable.maxByOrNull { it.width * it.height } ?: sizes.minByOrNull { it.width * it.height })
    }

    private fun createSession(camera: CameraDevice) {
        val reader = imageReader ?: return
        val previewSurface = previewView.holder.surface
        val targets = listOf<Surface>(previewSurface, reader.surface)
        @Suppress("DEPRECATION")
        camera.createCaptureSession(targets, object : CameraCaptureSession.StateCallback() {
            override fun onConfigured(session: CameraCaptureSession) {
                captureSession = session
                try {
                    val request = camera.createCaptureRequest(CameraDevice.TEMPLATE_PREVIEW)
                    request.addTarget(previewSurface)
                    request.addTarget(reader.surface)
                    request.set(CaptureRequest.CONTROL_AF_MODE, CaptureRequest.CONTROL_AF_MODE_CONTINUOUS_PICTURE)
                    request.set(CaptureRequest.FLASH_MODE, CaptureRequest.FLASH_MODE_OFF)
                    previewRequest = request
                    session.setRepeatingRequest(request.build(), null, backgroundHandler)
                    runOnUiThread { if (torchAvailable) torchButton.isEnabled = true }
                } catch (e: Exception) {
                    runOnUiThread { statusText.text = "Camera preview failed: ${e.message}" }
                }
            }

            override fun onConfigureFailed(session: CameraCaptureSession) {
                runOnUiThread { statusText.text = "Could not start the camera preview." }
            }
        }, backgroundHandler)
    }

    /** Copy the Y (luminance) plane into a compact byte array. */
    private fun lumaFrom(image: android.media.Image): ByteArray {
        val w = image.width
        val h = image.height
        val plane = image.planes[0]
        val buffer = plane.buffer
        val rowStride = plane.rowStride
        val pixelStride = plane.pixelStride
        val out = ByteArray(w * h)
        if (pixelStride == 1) {
            for (row in 0 until h) {
                val base = row * rowStride
                if (base + w <= buffer.limit()) {
                    buffer.position(base)
                    buffer.get(out, row * w, w)
                }
            }
        } else {
            for (row in 0 until h) {
                val base = row * rowStride
                for (col in 0 until w) {
                    val idx = base + col * pixelStride
                    if (idx < buffer.limit()) out[row * w + col] = buffer.get(idx)
                }
            }
        }
        return out
    }

    private fun finishWith(pairing: QrPairing) {
        if (isFinishing) return
        turnTorchOff()
        setResult(RESULT_OK, Intent()
            .putExtra("code", pairing.code)
            .putExtra("host_id", pairing.hostId)
            .putExtra("host", pairing.host)
            .putExtra("port", pairing.port)
            .putExtra("helper_port", pairing.helperPort)
            .putExtra("mac", pairing.mac))
        finish()
    }

    private fun toggleTorch() {
        if (!torchAvailable) return
        val next = !torchOn
        // The camera is open, so setTorchMode() fails with CAMERA_IN_USE.
        // Set the flash mode in the preview request instead.
        val builder = previewRequest
        val session = captureSession
        if (builder != null && session != null) {
            try {
                builder.set(
                    CaptureRequest.FLASH_MODE,
                    if (next) CaptureRequest.FLASH_MODE_TORCH else CaptureRequest.FLASH_MODE_OFF,
                )
                session.setRepeatingRequest(builder.build(), null, backgroundHandler)
                torchOn = next
                torchButton.text = if (torchOn) "Torch off" else "Torch on"
            } catch (e: Exception) {
                torchOn = false
                torchButton.text = "Torch on"
                statusText.text = "Could not toggle the torch: ${e.message}"
            }
            return
        }
        val id = cameraId ?: return
        val manager = getSystemService(Context.CAMERA_SERVICE) as CameraManager
        try {
            manager.setTorchMode(id, next)
            torchOn = next
            torchButton.text = if (torchOn) "Torch off" else "Torch on"
        } catch (e: Exception) {
            torchOn = false
            torchButton.text = "Torch on"
            statusText.text = "Could not toggle the torch: ${e.message}"
        }
    }

    private fun turnTorchOff() {
        if (!torchOn) return
        torchOn = false
        if (::torchButton.isInitialized) torchButton.text = "Torch on"
        val builder = previewRequest
        val session = captureSession
        if (builder != null && session != null) {
            try {
                builder.set(CaptureRequest.FLASH_MODE, CaptureRequest.FLASH_MODE_OFF)
                session.setRepeatingRequest(builder.build(), null, backgroundHandler)
                return
            } catch (_: Exception) {
            }
        }
        val id = cameraId ?: return
        try {
            val manager = getSystemService(Context.CAMERA_SERVICE) as CameraManager
            manager.setTorchMode(id, false)
        } catch (_: Exception) {
        }
    }

    private fun stopCamera() {
        try {
            captureSession?.close()
        } catch (_: Exception) {
        }
        captureSession = null
        try {
            cameraDevice?.close()
        } catch (_: Exception) {
        }
        cameraDevice = null
        try {
            imageReader?.close()
        } catch (_: Exception) {
        }
        imageReader = null
        previewRequest = null
        started = false
    }
}

/** Dims the preview and leaves a centered square window for the QR code. */
private class ViewfinderView(context: Context) : View(context) {
    private val dim = Paint().apply { color = 0x99000000.toInt() }
    private val border = Paint().apply {
        color = Color.WHITE
        style = Paint.Style.STROKE
        strokeWidth = 5f
        isAntiAlias = true
    }

    override fun onDraw(canvas: Canvas) {
        val side = minOf(width, height) * 0.65f
        val left = (width - side) / 2f
        val top = (height - side) / 2f
        val right = left + side
        val bottom = top + side
        canvas.drawRect(0f, 0f, width.toFloat(), top, dim)
        canvas.drawRect(0f, bottom, width.toFloat(), height.toFloat(), dim)
        canvas.drawRect(0f, top, left, bottom, dim)
        canvas.drawRect(right, top, width.toFloat(), bottom, dim)
        canvas.drawRect(left, top, right, bottom, border)
    }
}
