"""Speech to text. Callers use `backend.speech.front.get_engine()`.

Only this package may import a speech library (tests/test_design/test_speech_front_door.py).
This file imports nothing from the package, so no import loop forms.
"""
