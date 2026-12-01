# Copyright (c) 2026 Kevin Lux
# SPDX-License-Identifier: AGPL-3.0-only

import uuid
import json
import numpy as np
import librosa
import heket_config
import os
from datetime import datetime
from io import BytesIO
import librosa.display
import matplotlib.pyplot as plt
import re
import random
import turtlepond.dates
from pathlib import Path
from collections import Counter
import heket_common

def load_model_from_file(file):
    if file.endswith(".pkl"):

        return resolve_class(RandomForestModel)(file)
        return RandomForestModel(file)
    elif file.endswith(".keras"):
        return resolve_class(CnnModel)(file)
        return CnnModel(file)
    elif file.startswith("BirdNET"):
        return resolve_class(BirdNETModel)(file)
        return BirdNETModel(file)
    elif file == "":
        return EmptyModel()
    else:
        raise NotImplementedError()

def load_model_from_mode(mode, sample_rate=None, slice_time=None):
    if mode in ["mfcc_simple","mfcc_deltas"]:
        return resolve_class(RandomForestModel)(mode=heket_config.MODEL_LEVEL, sample_rate=sample_rate, slice_time=slice_time)
    elif mode in ["cnn_sg"]:
        return resolve_class(CnnModel)(mode=heket_config.MODEL_LEVEL, sample_rate=sample_rate, slice_time=slice_time)
    else:
        print("Unknown operating mode", mode)
        return None

def generate_spectrogram(wav_file, output_file, n_mels=128):
    # Load audio
    y, sr = librosa.load(wav_file, sr=heket_config.SAMPLE_RATE)

    # Generate mel spectrogram
    mel = librosa.feature.melspectrogram(y=y, sr=sr, n_mels=n_mels)

    # Convert to decibels
    mel_db = librosa.power_to_db(mel, ref=np.max)

    # Create figure
    plt.figure(figsize=(10, 3), dpi=50)

    # Render spectrogram
    plt.imshow(mel_db, aspect='auto', origin='lower', cmap='inferno')

    # Remove axes/borders
    plt.axis('off')

    # Remove padding/margins
    plt.tight_layout(pad=0)

    # Save image
    # plt.savefig(output_file, bbox_inches='tight', pad_inches=0)

    # Cleanup matplotlib memory
	
    buf = BytesIO()
    plt.savefig(buf, format='png', bbox_inches='tight', pad_inches=0)
    buf.seek(0)

    plt.close('all')

    return buf

class HeketModel:
    file = ""
    model = None
    sample_rate = heket_config.SAMPLE_RATE
    slice_time = heket_config.SLICE_TIME
    meta_data = {}
    
    def predict(self, path):
        raise NotImplementedError()

    def extract_features_from_file(self, file):
        y, sr = librosa.load(file, sr=heket_config.SAMPLE_RATE)
        return self.extract_features_from_audio(y, sr)

    def wav_files(self, folder):
        if not os.path.isdir(folder):
            return []

        return [
            os.path.join(folder, file)
            for file in sorted(os.listdir(folder))
            if file.endswith(".wav")
        ]

    def process_metadata(self):
        self.sample_rate = self.meta_data["sample_rate"]
        self.slice_time = self.meta_data["slice_duration"]

    def get_files(self, source_path, label):
        #source path = root of _labeled_ recordings
        local_files = self.wav_files(heket_common.specs_to_directory(base_folder=source_path, label=label, duration=heket_config.SLICE_TIME))
        contrib_files = self.wav_files(heket_common.specs_to_directory(base_folder=os.path.join(source_path, "../", "contrib"), label=label, duration=heket_config.SLICE_TIME))

        contrib_count = max(0, len(contrib_files) - len(local_files))

        if contrib_count < len(contrib_files):
            contrib_files = random.sample(contrib_files, contrib_count)

        return contrib_files + local_files

    def save_metadata(self):
        json_file = self.file.replace(Path(self.file).suffix,".json")

        with open(json_file, "w") as file:
            json.dump(self.meta_data, file)        

    def load_metadata(self):
        md_file = self.file.replace(Path(self.file).suffix,".json")
        if Path(md_file).is_file():
            with open(md_file, "r", encoding="utf-8") as file:
                data = json.load(file)            
            self.meta_data = data
            self.process_metadata()
        else:
            #with no meta data default to the current config
            self.sample_rate = heket_config.SAMPLE_RATE
            self.slice_time = heket_config.SLICE_TIME

class EmptyModel(HeketModel):
    pass

class RandomForestModel(HeketModel):
    mode = "unknown"
    
    def __init__(self, file=None, mode=None, sample_rate=None, slice_time=None):
        import joblib
        
        if file is not None:
            self.file = file
            self.model = joblib.load(file)
            self.load_metadata()
        else:
            self.sample_rate=sample_rate
            self.slice_time=slice_time

        if mode is None:
            if self.model.n_features_in_ == 20:
                self.mode = "mfcc_simple"
            elif self.model.n_features_in_ == 80:
                self.mode = "mfcc_deltas"
        else:
            self.mode = mode

        print("Set mode to", self.mode)
            
    def extract_features_from_audio(self, y, sr):
        if self.mode == "mfcc_simple":
            return self._extract_features_simple(y, sr)
        elif self.mode == "mfcc_deltas":
            return self._extract_features_more_details(y, sr)
        else:
            print("Unknown model shape")
            return None
            
    def predict(self, features):
        probs = self.model.predict_proba([features])[0]
        idx = probs.argmax()
        species = self.model.classes_[idx]
        confidence = float(probs[idx])
        return species, confidence

    def _extract_features_simple(self, y, sr):
        # MFCCs (very effective for audio classification)
        mfcc = librosa.feature.mfcc(y=y, sr=sr, n_mfcc=20)
        
        # Take mean across time
        return np.mean(mfcc, axis=1)

    def _extract_features_more_details(self, y, sr):
        mfcc = librosa.feature.mfcc(y=y, sr=sr, n_mfcc=20)
        
        mfcc_mean = np.mean(mfcc, axis=1)
        mfcc_std  = np.std(mfcc, axis=1)

        delta = librosa.feature.delta(mfcc)

        delta_mean = np.mean(delta, axis=1)
        delta_std  = np.std(delta, axis=1)

        features = np.concatenate([
            mfcc_mean,
            mfcc_std,
            delta_mean,
            delta_std
        ])
        
        return features

    def train(self, source_path):
        from sklearn.ensemble import RandomForestClassifier
        from sklearn.model_selection import train_test_split
        from sklearn.metrics import classification_report
        import joblib
        print("Training using random forest classifier")
        X = []
        y = []

        labels = os.listdir(source_path)

        for label in sorted(labels):
            for file in self.get_files(source_path, label):
#            folder = os.path.join(source_path, label)
 #           for file in os.listdir(folder):
  #              if file.endswith(".wav"):
                #path = os.path.join(folder, file)
                features = self.extract_features_from_file(file)
                X.append(features)
                y.append(label)

        X = np.array(X)

        X_train = X
        y_train = y

        model = RandomForestClassifier(n_estimators=100)
        model.fit(X_train, y_train)

        # Save model
        self.file = os.path.join(heket_config.CUSTOM_MODEL_DIR, "frog_model_" + datetime.now().strftime("%Y%m%d_%H%M%S") + ".pkl")
        joblib.dump(model, self.file)
        print("Classes:", model.classes_)
        print(f"Model saved as {self.file}")
        self.meta_data = {"metadata_version": 1, "uuid": str(uuid.uuid4()), "filename": Path(self.file).name, "creation_date": turtlepond.dates.get_epoch(), "sample_rate": self.sample_rate,
                          "slice_duration": self.slice_time, "labels": model.classes_.tolist()}
        
class CnnModel(HeketModel):
    label_file = ""
    labels = []
    mode = "unknown"
    
    def __init__(self, file=None, mode=None, sample_rate=None, slice_time=None):
        from tensorflow import keras
        
        if file is not None:
            self.file = file
            self.load_metadata()
            if "_sg" in file:
                self.mode = "cnn_sg"
            self.model = keras.models.load_model(file)
            if len(self.labels) == 0:
                #may not be present in the json metadata, try loading elsewhere for legacy
                self.label_file = self.file.replace(".keras", ".labels")
                print(f"Loading labels from {self.label_file}")
                with open(self.label_file) as f:
                    self.labels = [line.strip() for line in f]
            print(self.labels)
        else:
            self.mode = mode
            self.sample_rate=sample_rate
            self.slice_time=slice_time

        print(self.slice_time)

    def process_metadata(self):
        super().process_metadata()
        self.labels = self.meta_data["labels"]

    def predict(self, features):
        features = np.expand_dims(features, axis=0)
        features = features[..., np.newaxis]

        probs = self.model.predict(features)[0]
        
        idx = probs.argmax()
        
#        print(probs)
#        print(self.labels)

        species = self.labels[idx]

        confidence = float(probs[idx])

        return species, confidence

    def extract_features_from_audio(self, y, sr):
        if self.mode == "cnn_sg":
            return self._extract_features_cnn(y, sr)
        else:
            raise NotImplementedError()
            return None

    def normalize_audio(self, y, sr):
        TARGET_SAMPLES = int(self.slice_time * sr)

        if len(y) > TARGET_SAMPLES:
            y = y[:TARGET_SAMPLES]

        elif len(y) < TARGET_SAMPLES:
            padding = TARGET_SAMPLES - len(y)
            y = np.pad(y, (0, padding))

        return y, sr
        
    def _extract_features_cnn(self, y, sr):
        y, sr = self.normalize_audio(y, sr)

        mel = librosa.feature.melspectrogram( y=y, sr=sr, n_mels=64 )

        mel_db = librosa.power_to_db(mel)

        return mel_db

    def train(self, source_path):
        from sklearn.preprocessing import LabelEncoder
        from tensorflow import keras
        from tensorflow.keras import layers
        print("Using CNN..")
        X = []
        y = []
        files = []
        batch_size = 16

        labels = os.listdir(source_path)

        # Load dataset
        for label in labels:
            for file in self.get_files(source_path, label):
                features = self.extract_features_from_file(file)

                X.append(features)
                y.append(label)
                files.append(file)

        X = np.array(X)
        X = X[..., np.newaxis]

        # Encode labels as integers
        encoder = LabelEncoder()
        y_encoded = encoder.fit_transform(y)

        # Build CNN model
        model = keras.Sequential([
            layers.Input(shape=(64, 469, 1)),
            layers.Conv2D(32, (3,3), activation='relu'),
            layers.MaxPooling2D((2,2)),
            layers.Conv2D(64, (3,3),  activation='relu'),
            layers.MaxPooling2D((2,2)),
            layers.Flatten(),
            layers.Dense(64, activation='relu' ),
            layers.Dense(len(labels), activation='softmax')
        ])

        # Configure training
        model.compile(optimizer='adam', loss='sparse_categorical_crossentropy', metrics=['accuracy'])

        # Train
        history = model.fit(X, y_encoded, epochs=10, batch_size=batch_size )

        self.file = os.path.join(heket_config.CUSTOM_MODEL_DIR, "frog_model_cnn_sg_" +  datetime.now().strftime("%Y%m%d_%H%M%S") + ".keras")
        model.save(self.file)
        
        #label_file = self.file.replace(".keras", ".labels")

        #with open(label_file, "w") as f:
        #    for label in encoder.classes_:
        #        f.write(f"{label}\n")

        predictions = model.predict(X)
        loss_fn = keras.losses.SparseCategoricalCrossentropy(
            reduction="none"
        )

        losses = loss_fn(y_encoded, predictions).numpy()        

        loss_file = self.file.replace(".keras",".loss")
        with open(loss_file, "w") as f:
            for path, loss in sorted(
                zip(files, losses),
                key=lambda x: x[1],
                reverse=True
            ):
                f.write(f"{loss}\t{path}\n")

        
        print(f"Model saved as {self.file}")
        #print(f"Labels saved as {label_file}")    
        print("Classes:", encoder.classes_)
        training = {"epochs": len(history.history["loss"]),
            "batch_size": batch_size,
            "optimizer": model.optimizer.name,
            "loss_function": model.loss,
            "training_loss": float(history.history["loss"][-1]),
            "training_accuracy": float(history.history["accuracy"][-1]),
            "training_samples": len(X),
            "class_counts": dict(Counter(y))
        }

        print(history.history["loss"])
        print(history.history["accuracy"])

        self.meta_data = {"metadata_version": 1, "uuid": str(uuid.uuid4()), "filename": Path(self.file).name, "creation_date": turtlepond.dates.get_epoch(), "sample_rate": self.sample_rate,
                          "slice_duration": self.slice_time, "labels": encoder.classes_.tolist(), "training": training}
    
class BirdNETModel(HeketModel):
    label_file = ""
    labels = []
    
    RANDOM = np.random.RandomState(1)
    
    def __init__(self, file=None, mode=None):
        from tensorflow import lite as tflite
        
        if file is not None:
            self.file = file
            self.model = tflite.Interpreter(model_path=file, num_threads=4)
            self.input_layer_index = self.model.get_input_details()[0]["index"]
            self.output_layer_index = self.model.get_output_details()[0]["index"]
            self.label_file = self.file
            self.label_file = re.sub(r"_Model_.*$", "_Labels.txt", self.label_file)

            with open(self.label_file) as f:
                self.labels = [line.strip() for line in f]     

    def predict(self, features):
        self.model.resize_tensor_input(self.input_layer_index, [len(features), *features[0].shape])
        self.model.allocate_tensors()

        # Make a prediction (Audio only for now)
        self.model.set_tensor(self.input_layer_index, np.array(features, dtype="float32"))
        self.model.invoke()
        prediction = self.model.get_tensor(self.output_layer_index)
        for row in prediction:
            probs = self.softmax(row)
            idx = np.argmax(probs)
        
            print(probs[idx])
            print(self.labels[idx])
        
        return prediction
        return species, confidence
        
    def softmax(self, x):
        e = np.exp(x - np.max(x))
        return e / e.sum()
        
    def extract_features_from_audio(self, y, sr):
        return self._extract_features(y, sr)

    def splitSignal(self, sig, rate, seconds, overlap, minlen):
        """ (from BirdNET-Analyzer)
        """
        sig_splits = []

        for i in range(0, len(sig), int((seconds - overlap) * rate)):
            split = sig[i : i + int(seconds * rate)]

            # End of signal?
            if len(split) < int(minlen * rate):
                break

            # Signal chunk too short?
            if len(split) < int(rate * seconds):
                split = np.hstack((split, self.noise(split, (int(rate * seconds) - len(split)), 0.5)))

            sig_splits.append(split)

        return sig_splits

    def noise(self, sig, shape, amount=None):
        """Creates noise. (from BirdNET-Analyzer)

        Creates a noise vector with the given shape.

        Args:
        sig: The original audio signal.
        shape: Shape of the noise.
        amount: The noise intensity.

        Returns:
        An numpy array of noise with the given shape.
        """
        # Random noise intensity
        if amount == None:
            amount = self.RANDOM.uniform(0.1, 0.5)

        # Create Gaussian noise
        try:
            noise = self.RANDOM.normal(min(sig) * amount, max(sig) * amount, shape)
        except:
            noise = np.zeros(shape)

        return noise.astype("float32")
        
    def _extract_features(self, y, sr):
        chunks = self.splitSignal(y, sr, 3, 0, 3)
        return chunks

    def train(self, source_path):
        pass

_override = heket_common.load_override("heket_classifier.py")

def resolve_class(cls):
    return getattr(_override, cls.__name__, cls)