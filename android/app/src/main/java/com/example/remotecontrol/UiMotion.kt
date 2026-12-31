package com.example.remotecontrol

import android.animation.ValueAnimator
import android.content.Context
import android.graphics.Canvas
import android.graphics.Color
import android.graphics.ColorFilter
import android.graphics.LinearGradient
import android.graphics.Matrix
import android.graphics.Paint
import android.graphics.Path
import android.graphics.PixelFormat
import android.graphics.RadialGradient
import android.graphics.RectF
import android.graphics.RenderEffect
import android.graphics.Shader
import android.graphics.drawable.Drawable
import android.os.Build
import android.util.AttributeSet
import android.view.MotionEvent
import android.view.View
import android.view.animation.DecelerateInterpolator
import android.view.animation.LinearInterpolator
import android.widget.TextView
import java.util.WeakHashMap

/**
 * Light motion for the phone app. Same look as the preview, framework only:
 * ShinyText (title shine), BlurText-style entrance, SpotlightCard (card
 * highlight under the finger), GlareHover (light sweep on a button press) and
 * CountUp (numbers count to the new value). All motion is off when the phone
 * has animations turned off in system settings.
 */
object UiMotion {
    private val counters = WeakHashMap<TextView, ValueAnimator>()

    /** True when the system lets apps run animations. */
    fun motionOn(context: Context): Boolean = ValueAnimator.areAnimatorsEnabled()

    /** BlurText: fade and blur the view in, with an optional delay. */
    fun blurIn(view: View, delayMs: Long = 0L) {
        if (!motionOn(view.context)) return
        val density = view.resources.displayMetrics.density
        view.alpha = 0f
        view.translationY = 6f * density
        view.postDelayed({
            if (!view.isAttachedToWindow) {
                view.alpha = 1f
                view.translationY = 0f
                return@postDelayed
            }
            if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.S) {
                ValueAnimator.ofFloat(10f, 0f).apply {
                    duration = 380L
                    addUpdateListener { anim ->
                        val r = (anim.animatedValue as Float) * density
                        view.setRenderEffect(
                            if (r > 0.2f) RenderEffect.createBlurEffect(r, r, Shader.TileMode.CLAMP) else null
                        )
                    }
                    start()
                }
            }
            view.animate().alpha(1f).translationY(0f)
                .setDuration(360L).setInterpolator(DecelerateInterpolator()).start()
        }, delayMs)
    }

    /** AnimatedList entrance: blur each view in one after the other. */
    fun staggerIn(views: List<View>, stepMs: Long = 70L) {
        views.forEachIndexed { i, v -> blurIn(v, i * stepMs) }
    }

    /** GlareHover: a short light band sweeps over the view on press. */
    fun attachGlare(view: View, radiusDp: Float = 10f) {
        if (!motionOn(view.context)) return
        val density = view.resources.displayMetrics.density
        val glare = GlareDrawable(radiusDp * density, view.context.getColor(R.color.rc_glare))
        view.addOnLayoutChangeListener { _, l, t, r, b, _, _, _, _ ->
            glare.setBounds(0, 0, r - l, b - t)
        }
        view.overlay.add(glare)
        view.setOnTouchListener { v, e ->
            when (e.actionMasked) {
                MotionEvent.ACTION_DOWN -> {
                    v.isPressed = true
                    glare.sweep()
                }
                MotionEvent.ACTION_UP, MotionEvent.ACTION_CANCEL -> v.isPressed = false
            }
            false
        }
    }

    /** SpotlightCard: a card that shows a soft accent light where the finger is. */
    fun attachSpotlight(view: View, selected: Boolean = false) {
        if (!motionOn(view.context)) return
        val ctx = view.context
        val density = ctx.resources.displayMetrics.density
        val d = SpotlightDrawable(
            cornerRadius = ctx.resources.getDimension(R.dimen.radius_card),
            fillColor = ctx.getColor(if (selected) R.color.rc_surface_high else R.color.rc_surface),
            strokeColor = ctx.getColor(if (selected) R.color.rc_accent else R.color.rc_line),
            strokeWidth = density,
            spotColor = ctx.getColor(R.color.rc_accent_spot),
        )
        view.background = d
        view.setOnTouchListener { v, e ->
            when (e.actionMasked) {
                MotionEvent.ACTION_DOWN, MotionEvent.ACTION_MOVE ->
                    d.setSpot(e.x, e.y, v.resources.displayMetrics.density * 220f)
                MotionEvent.ACTION_UP, MotionEvent.ACTION_CANCEL -> d.clearSpot()
            }
            false
        }
    }

    /** CountUp: show a number moving from the old value to the new value. */
    fun countUp(textView: TextView, from: Int, to: Int, format: (Int) -> String, durationMs: Long = 380L) {
        counters.remove(textView)?.cancel()
        if (!motionOn(textView.context) || from == to || !textView.isAttachedToWindow) {
            textView.text = format(to)
            return
        }
        val anim = ValueAnimator.ofInt(from, to).apply {
            duration = durationMs
            interpolator = DecelerateInterpolator()
            addUpdateListener { a -> textView.text = format(a.animatedValue as Int) }
        }
        counters[textView] = anim
        anim.start()
    }
}

/** ShinyText: a slow light band moves across the text. */
class ShinyTextView @JvmOverloads constructor(
    context: Context,
    attrs: AttributeSet? = null,
    defStyleAttr: Int = android.R.attr.textViewStyle,
) : TextView(context, attrs, defStyleAttr) {
    private val baseColor = context.getColor(R.color.rc_text)
    private val shineColor = context.getColor(R.color.rc_accent_shine)
    private var position = 0f
    private var shader: LinearGradient? = null
    private val matrix = Matrix()
    private val animator = ValueAnimator.ofFloat(0f, 1f).apply {
        duration = 2600L
        repeatCount = ValueAnimator.INFINITE
        interpolator = LinearInterpolator()
        addUpdateListener {
            position = it.animatedValue as Float
            invalidate()
        }
    }

    override fun onSizeChanged(w: Int, h: Int, oldw: Int, oldh: Int) {
        super.onSizeChanged(w, h, oldw, oldh)
        val span = w.coerceAtLeast(1).toFloat()
        shader = LinearGradient(
            -span, 0f, 0f, 0f,
            intArrayOf(baseColor, shineColor, baseColor),
            floatArrayOf(0f, 0.5f, 1f),
            Shader.TileMode.CLAMP,
        )
    }

    override fun onDraw(canvas: Canvas) {
        val sh = shader
        if (sh != null && UiMotion.motionOn(context)) {
            val span = width.coerceAtLeast(1).toFloat()
            matrix.setTranslate(position * 2f * span, 0f)
            sh.setLocalMatrix(matrix)
            paint.shader = sh
            super.onDraw(canvas)
            paint.shader = null
        } else {
            paint.shader = null
            super.onDraw(canvas)
        }
    }

    override fun onAttachedToWindow() {
        super.onAttachedToWindow()
        if (UiMotion.motionOn(context)) animator.start()
    }

    override fun onDetachedFromWindow() {
        animator.cancel()
        super.onDetachedFromWindow()
    }
}

/** Card background with a round accent light at the last touch point. */
class SpotlightDrawable(
    private val cornerRadius: Float,
    private val fillColor: Int,
    private val strokeColor: Int,
    private val strokeWidth: Float,
    private val spotColor: Int,
) : Drawable() {
    private val fillPaint = Paint(Paint.ANTI_ALIAS_FLAG).apply {
        style = Paint.Style.FILL
        color = fillColor
    }
    private val strokePaint = Paint(Paint.ANTI_ALIAS_FLAG).apply {
        style = Paint.Style.STROKE
        color = strokeColor
        strokeWidth = strokeWidth
    }
    private val spotPaint = Paint(Paint.ANTI_ALIAS_FLAG).apply { style = Paint.Style.FILL }
    private val rect = RectF()
    private val clip = Path()
    private var spotShader: RadialGradient? = null

    fun setSpot(x: Float, y: Float, spotRadius: Float) {
        spotShader = RadialGradient(x, y, spotRadius.coerceAtLeast(1f), spotColor, Color.TRANSPARENT, Shader.TileMode.CLAMP)
        invalidateSelf()
    }

    fun clearSpot() {
        spotShader = null
        invalidateSelf()
    }

    override fun draw(canvas: Canvas) {
        rect.set(bounds)
        clip.reset()
        clip.addRoundRect(rect, cornerRadius, cornerRadius, Path.Direction.CW)
        canvas.save()
        canvas.clipPath(clip)
        canvas.drawRect(rect, fillPaint)
        val sh = spotShader
        if (sh != null) {
            spotPaint.shader = sh
            canvas.drawRect(rect, spotPaint)
        }
        canvas.restore()
        canvas.drawRoundRect(rect, cornerRadius, cornerRadius, strokePaint)
    }

    override fun setAlpha(alpha: Int) {}

    override fun setColorFilter(colorFilter: ColorFilter?) {}

    @Deprecated("Deprecated in Java")
    override fun getOpacity(): Int = PixelFormat.TRANSLUCENT
}

/** Drawable overlay that draws the diagonal light band for the glare sweep. */
private class GlareDrawable(private val corner: Float, private val glareColor: Int) : Drawable() {
    private val paint = Paint(Paint.ANTI_ALIAS_FLAG)
    private val clip = Path()
    private val rect = RectF()
    private var progress = -1f
    private val animator = ValueAnimator.ofFloat(0f, 1f).apply {
        duration = 460L
        interpolator = DecelerateInterpolator()
        addUpdateListener {
            progress = it.animatedValue as Float
            invalidateSelf()
        }
    }

    fun sweep() {
        animator.cancel()
        progress = 0f
        animator.start()
    }

    override fun draw(canvas: Canvas) {
        if (progress < 0f || bounds.width() == 0) return
        val w = bounds.width().toFloat()
        val h = bounds.height().toFloat()
        val band = w * 0.45f
        val x = -band + (w + band) * progress
        paint.shader = LinearGradient(
            x, 0f, x + band, 0f,
            intArrayOf(Color.TRANSPARENT, glareColor, Color.TRANSPARENT),
            null,
            Shader.TileMode.CLAMP,
        )
        rect.set(0f, 0f, w, h)
        clip.reset()
        clip.addRoundRect(rect, corner, corner, Path.Direction.CW)
        canvas.save()
        canvas.clipPath(clip)
        canvas.drawRect(rect, paint)
        canvas.restore()
    }

    override fun setAlpha(alpha: Int) {}

    override fun setColorFilter(colorFilter: ColorFilter?) {}

    @Deprecated("Deprecated in Java")
    override fun getOpacity(): Int = PixelFormat.TRANSLUCENT
}
