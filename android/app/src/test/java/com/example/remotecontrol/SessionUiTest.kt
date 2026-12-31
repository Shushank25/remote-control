package com.example.remotecontrol

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

/** JVM tests for the session screen helpers. No Android framework. */
class SessionUiTest {
    @Test
    fun eachEventSetsItsPill() {
        assertEquals(SessionPill.CONNECTING, SessionUi.pillFor(SessionEvent.STARTED))
        assertEquals(SessionPill.CONNECTED, SessionUi.pillFor(SessionEvent.CONNECTED))
        assertEquals(SessionPill.RECONNECTING, SessionUi.pillFor(SessionEvent.RETRY))
        assertEquals(SessionPill.OFFLINE, SessionUi.pillFor(SessionEvent.STOPPED))
    }

    @Test
    fun railCombosUseSuperAndAlt() {
        assertEquals(KeyCombo(KEY_D, MOD_SUPER), SessionUi.showDesktopCombo())
        assertEquals(KeyCombo(KEY_TAB, MOD_ALT), SessionUi.switchWindowsCombo())
    }

    @Test
    fun frameRateMapsToQualityPreset() {
        assertEquals(0, SessionUi.presetForFps(20))
        assertEquals(1, SessionUi.presetForFps(30))
        assertEquals(2, SessionUi.presetForFps(60))
        assertEquals(-1, SessionUi.presetForFps(45))
    }

    @Test
    fun toggleSetsAndClearsOneModifier() {
        val ctrl = 1
        val alt = 2
        var mods = 0
        mods = SessionUi.toggleModifier(mods, ctrl)
        assertTrue(SessionUi.modifierOn(mods, ctrl))
        assertFalse(SessionUi.modifierOn(mods, alt))
        mods = SessionUi.toggleModifier(mods, ctrl)
        assertFalse(SessionUi.modifierOn(mods, ctrl))
    }

    @Test
    fun toggleKeepsOtherModifiers() {
        val ctrl = 1
        val alt = 2
        val shift = 4
        var mods = SessionUi.toggleModifier(0, ctrl)
        mods = SessionUi.toggleModifier(mods, alt)
        assertTrue(SessionUi.modifierOn(mods, ctrl))
        assertTrue(SessionUi.modifierOn(mods, alt))
        assertFalse(SessionUi.modifierOn(mods, shift))
        mods = SessionUi.toggleModifier(mods, alt)
        assertTrue(SessionUi.modifierOn(mods, ctrl))
        assertFalse(SessionUi.modifierOn(mods, alt))
    }

    @Test
    fun aTapOnDifferentKeyDoesNotChangeModifiers() {
        val ctrl = 1
        var mods = SessionUi.toggleModifier(0, ctrl)
        assertEquals(mods, SessionUi.toggleModifier(mods, 0))
        assertTrue(SessionUi.modifierOn(mods, ctrl))
    }

    @Test
    fun frameGateSkipsPFramesAfterGapUntilKeyframe() {
        val gate = SessionUi.FrameGate()
        assertTrue(gate.shouldSubmit(false))
        assertTrue(gate.shouldSubmit(true))
        gate.onGap()
        assertFalse(gate.shouldSubmit(false))
        assertFalse(gate.shouldSubmit(false))
        assertTrue(gate.waitingKey)
        // The next keyframe clears the wait, and later P-frames decode again.
        assertTrue(gate.shouldSubmit(true))
        assertFalse(gate.waitingKey)
        assertTrue(gate.shouldSubmit(false))
    }
}
