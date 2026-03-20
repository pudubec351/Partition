# transcriber.py
import os
import numpy as np
import librosa
import pretty_midi
import music21


class Transcriber:
    """Transcrit une piste audio séparée en partition (MIDI → MusicXML/PDF)."""

    def __init__(self, output_dir="partitions"):
        self.output_dir = output_dir
        os.makedirs(output_dir, exist_ok=True)

    def audio_to_midi(self, audio_path, instrument_name="Piano"):
        """
        Convertit un fichier audio en MIDI via détection de pitch (pYIN).
        Fonctionne pour toute piste monophonique ou quasi-monophonique
        (vocals, bass, mélodie instrument).
        """
        y, sr = librosa.load(audio_path, sr=22050, mono=True)

        # Détection de pitch avec pYIN (robuste, gère le silence)
        f0, voiced_flag, voiced_probs = librosa.pyin(
            y, fmin=librosa.note_to_hz('C2'),
            fmax=librosa.note_to_hz('C7'),
            sr=sr
        )

        # Temps correspondant à chaque frame
        times = librosa.times_like(f0, sr=sr)

        # Détection d'onset pour le rythme
        onset_frames = librosa.onset.onset_detect(y=y, sr=sr, backtrack=True)
        onset_times = librosa.frames_to_time(onset_frames, sr=sr)

        # Estimation du tempo et des beats
        tempo, beats = librosa.beat.beat_track(y=y, sr=sr)
        if isinstance(tempo, np.ndarray):
            tempo = float(tempo[0])

        # Construction du MIDI
        midi = pretty_midi.PrettyMIDI(initial_tempo=tempo)
        program = pretty_midi.instrument_name_to_program(instrument_name)
        instrument = pretty_midi.Instrument(program=program)

        # Convertir les pitchs détectés en notes MIDI
        notes = self._pitches_to_notes(f0, voiced_flag, times, onset_times)

        for start, end, pitch in notes:
            velocity = 100
            note = pretty_midi.Note(
                velocity=velocity,
                pitch=pitch,
                start=start,
                end=end
            )
            instrument.notes.append(note)

        midi.instruments.append(instrument)

        # Sauvegarder le MIDI
        base_name = os.path.splitext(os.path.basename(audio_path))[0]
        midi_path = os.path.join(self.output_dir, f"{base_name}.mid")
        midi.write(midi_path)
        print(f"MIDI généré : {midi_path} ({len(notes)} notes, tempo={tempo:.0f} BPM)")
        return midi_path

    def audio_to_midi_drums(self, audio_path):
        """
        Transcription spécifique pour la batterie via détection d'onsets
        et séparation percussive.
        """
        y, sr = librosa.load(audio_path, sr=22050, mono=True)

        # Estimation du tempo
        tempo, beats = librosa.beat.beat_track(y=y, sr=sr)
        if isinstance(tempo, np.ndarray):
            tempo = float(tempo[0])

        midi = pretty_midi.PrettyMIDI(initial_tempo=tempo)
        # Canal 9 = percussion en MIDI
        drum_inst = pretty_midi.Instrument(program=0, is_drum=True)

        # Séparer les composantes percussives par bande de fréquence
        # Kick (basses fréquences), snare (mediums), hihat (aigus)
        S = np.abs(librosa.stft(y))
        freqs = librosa.fft_frequencies(sr=sr)

        drum_bands = [
            ("kick", 36, freqs < 150),
            ("snare", 38, (freqs >= 150) & (freqs < 5000)),
            ("hihat", 42, freqs >= 5000),
        ]

        for name, midi_note, freq_mask in drum_bands:
            S_band = S.copy()
            S_band[~freq_mask] = 0
            y_band = librosa.istft(S_band)

            onset_frames = librosa.onset.onset_detect(
                y=y_band, sr=sr, backtrack=False
            )
            onset_times = librosa.frames_to_time(onset_frames, sr=sr)

            for t in onset_times:
                note = pretty_midi.Note(
                    velocity=100,
                    pitch=midi_note,
                    start=float(t),
                    end=float(t) + 0.1
                )
                drum_inst.notes.append(note)

        midi.instruments.append(drum_inst)

        base_name = os.path.splitext(os.path.basename(audio_path))[0]
        midi_path = os.path.join(self.output_dir, f"{base_name}.mid")
        midi.write(midi_path)
        print(f"MIDI drums généré : {midi_path} ({len(drum_inst.notes)} hits, tempo={tempo:.0f} BPM)")
        return midi_path

    def midi_to_sheet(self, midi_path, fmt="musicxml"):
        """
        Convertit un fichier MIDI en partition via music21.
        Formats supportés : 'musicxml', 'lilypond', 'text'
        """
        score = music21.converter.parse(midi_path)

        # Quantiser les durées pour une partition plus lisible
        score.quantize(inPlace=True)

        base_name = os.path.splitext(os.path.basename(midi_path))[0]

        if fmt == "musicxml":
            out_path = os.path.join(self.output_dir, f"{base_name}.musicxml")
            score.write("musicxml", fp=out_path)
        elif fmt == "lilypond":
            out_path = os.path.join(self.output_dir, f"{base_name}.ly")
            score.write("lilypond", fp=out_path)
        elif fmt == "text":
            out_path = os.path.join(self.output_dir, f"{base_name}.txt")
            with open(out_path, "w") as f:
                f.write(score.show("text", returnStr=True))
        else:
            raise ValueError(f"Format inconnu : {fmt}")

        print(f"Partition générée : {out_path}")
        return out_path

    def transcribe_track(self, audio_path, instrument_name="Piano", is_drums=False):
        """Pipeline complète : audio → MIDI → partition MusicXML."""
        if is_drums:
            midi_path = self.audio_to_midi_drums(audio_path)
        else:
            midi_path = self.audio_to_midi(audio_path, instrument_name)

        sheet_path = self.midi_to_sheet(midi_path)
        return midi_path, sheet_path

    def transcribe_all(self, separated_dir):
        """
        Transcrit toutes les pistes d'un dossier Demucs.
        Attend les fichiers : vocals.wav, bass.wav, drums.wav, other.wav
        """
        track_config = {
            "vocals.wav": ("Choir Aahs", False),
            "bass.wav": ("Acoustic Bass", False),
            "drums.wav": ("drums", True),
            "other.wav": ("Acoustic Grand Piano", False),
        }

        results = {}
        for filename, (instrument, is_drums) in track_config.items():
            audio_path = os.path.join(separated_dir, filename)
            if not os.path.exists(audio_path):
                print(f"⚠ {filename} non trouvé, ignoré")
                continue

            print(f"\n--- Transcription de {filename} ({instrument}) ---")
            midi_path, sheet_path = self.transcribe_track(
                audio_path, instrument, is_drums
            )
            results[filename] = {"midi": midi_path, "sheet": sheet_path}

        return results

    def _pitches_to_notes(self, f0, voiced_flag, times, onset_times):
        """Convertit les pitchs détectés frame par frame en notes discrètes."""
        notes = []
        current_note = None
        min_duration = 0.05  # 50ms minimum

        for i, (freq, voiced) in enumerate(zip(f0, voiced_flag)):
            t = times[i]

            if not voiced or np.isnan(freq):
                # Silence : fermer la note en cours
                if current_note is not None:
                    start, pitch = current_note
                    if t - start >= min_duration:
                        notes.append((start, t, pitch))
                    current_note = None
                continue

            midi_pitch = int(np.round(librosa.hz_to_midi(freq)))
            midi_pitch = np.clip(midi_pitch, 0, 127)

            # Vérifier si on est sur un onset (nouvelle attaque)
            is_onset = any(abs(t - ot) < 0.03 for ot in onset_times)

            if current_note is None:
                current_note = (t, midi_pitch)
            elif midi_pitch != current_note[1] or is_onset:
                # Changement de note ou nouvel onset
                start, old_pitch = current_note
                if t - start >= min_duration:
                    notes.append((start, t, old_pitch))
                current_note = (t, midi_pitch)

        # Fermer la dernière note
        if current_note is not None:
            start, pitch = current_note
            end = times[-1] if len(times) > 0 else start + 0.1
            if end - start >= min_duration:
                notes.append((start, end, pitch))

        return notes
