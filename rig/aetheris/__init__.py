"""
Aetheris device UI: what the handheld's 2-inch screen shows (rig/aetheris_ui.py is the command to run it).

    theme.py     colours, fonts, sizes: change the look here
    screens.py   one drawing function per screen (boot, ready, analysing, result, menu, summary, message)
    app.py       the state machine: which screen, what the buttons do, the worker thread that shoots and scores
    engines.py   where answers come from: DemoEngine (no model, no camera) or RigEngine (rig/pi_screen.py + capture.py)
    displays.py  where pictures go: a desktop window (Tk), the SPI LCD (ST7789, hand-written driver), or PNG files
    buttons.py   where button presses come from: the trigger + focus buttons on GPIO, or the keyboard
    halo.py      the lit ring round the barrel: a light pattern per state, the LED strip on SPI1, previews

Only numpy and Pillow are needed to draw; Tk for the desktop window; spidev + gpiozero on the Pi.
"""
