# Copyright (c) 2026 Kevin Lux
# SPDX-License-Identifier: AGPL-3.0-only

import numpy as np
import heket_common

def create_dsp():
    return resolve_class(HeketDSP)()

class HeketDSP:
    def calculate_rms(self, audio_slice, sr=16000):
        window_size = int(sr * 0.020)

        rms_values = []

        for start in range(0, len(audio_slice) - window_size + 1, window_size):
            window = audio_slice[start:start + window_size]

            rms = np.sqrt(np.mean(window ** 2))

            rms_values.append(rms)

        return np.array(rms_values)

    def calculate_interestingness(self, audio_slice, sr):
        rms_values = self.calculate_rms(audio_slice=audio_slice,sr=sr)

        background = np.percentile(rms_values, 20)
        peak = np.percentile(rms_values, 95)

        prominence = peak / max(background, 1e-10)

#        print(f"Background: {background:.5f}")
#        print(f"Peak:       {peak:.5f}")
#        print(f"Prominence: {prominence:.2f}x")
        return {"score": float(prominence), "metric": "interesting", "method": "rms", "version": 0.1}

_override = heket_common.load_override("heket_dsp.py")

def resolve_class(cls):
    return getattr(_override, cls.__name__, cls)