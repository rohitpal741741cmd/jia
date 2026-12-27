import numpy as np
import sounddevice as sd
from faster_whisper import WhisperModel

model_size = "base"
model = WhisperModel(model_size, device="cpu", compute_type="int8")

fs = 16000
seconds = 5
print("बोलिए... 5 सेकंड रिकॉर्डिंग शुरू")
recording = sd.rec(int(seconds * fs), samplerate=fs, channels=1, dtype="float32")
sd.wait()

audio = recording.flatten()

segments, info = model.transcribe(audio, vad_filter=True, beam_size=5)
print(f"पहचानी गई भाषा: {info.language}")
for segment in segments:
    text = segment.text.strip()
    if text:
        print(text)
