// SPDX-License-Identifier: Apache-2.0
package org.lineageos.j706f.dolby;

import android.content.Context;
import android.content.SharedPreferences;

import java.util.EnumMap;
import java.util.concurrent.Executor;
import java.util.concurrent.Executors;
import java.util.function.Consumer;

final class DolbyController {
    enum Feature {
        // DAX3 DsParam IDs are not sequential. ID 104 selects the IEQ preset.
        BASS(111, R.string.dolby_bass),
        DIALOGUE(105, R.string.dolby_dialogue),
        LEVELER(103, R.string.dolby_leveler),
        SPEAKER(102, R.string.dolby_speaker),
        HEADPHONE(101, R.string.dolby_headphone);

        final int id;
        final int label;

        Feature(int id, int label) {
            this.id = id;
            this.label = label;
        }

        String key(int profile) {
            return profile + "." + name();
        }
    }

    static final class State {
        final boolean enabled;
        final int profile;
        final EnumMap<Feature, Boolean> features = new EnumMap<>(Feature.class);

        State(DolbyAudioEffect effect, boolean details) {
            enabled = effect.isActive();
            profile = details && enabled ? effect.profile() : 0;
            if (details && enabled) {
                for (Feature feature : Feature.values()) {
                    try {
                        features.put(feature, effect.feature(profile, feature.id));
                    } catch (RuntimeException unsupported) {
                        // Some endpoints do not expose every control.
                    }
                }
            }
        }
    }

    private static final String ENABLED = "enabled";
    private static final String PROFILE = "profile";

    // All three entry points share one session-0 handle, owned by this worker.
    private static final Executor WORKER = Executors.newSingleThreadExecutor();
    private static DolbyAudioEffect effect;
    private final SharedPreferences prefs;

    private DolbyController(Context context) {
        prefs = context.getSharedPreferences("dolby", Context.MODE_PRIVATE);
        if (effect == null) {
            effect = new DolbyAudioEffect();
        }
    }

    static void run(Context context, Consumer<DolbyController> action, boolean details,
            Consumer<State> result) {
        Context app = context.getApplicationContext();
        WORKER.execute(() -> {
            State state = null;
            try {
                DolbyController controller = new DolbyController(app);
                if (action != null) {
                    action.accept(controller);
                }
                state = new State(effect, details);
            } catch (RuntimeException unavailable) {
                if (effect != null) {
                    try {
                        effect.release();
                    } catch (RuntimeException ignored) {
                        // The audio server may already be gone.
                    }
                    effect = null;
                }
            }
            State snapshot = state;
            app.getMainExecutor().execute(() -> result.accept(snapshot));
        });
    }

    void toggle() {
        setActive(!effect.isActive());
    }

    void setActive(boolean enabled) {
        effect.setActive(enabled);
        prefs.edit().putBoolean(ENABLED, enabled).apply();
    }

    void select(int profile) {
        effect.select(profile);
        prefs.edit().putInt(PROFILE, profile).apply();
    }

    void setFeature(int profile, Feature feature, boolean enabled) {
        effect.setFeature(profile, feature.id, enabled);
        // A route may ignore a supported parameter without returning an error.
        if (effect.feature(profile, feature.id) == enabled) {
            prefs.edit().putBoolean(feature.key(profile), enabled).apply();
        }
    }

    void reset(int profile) {
        effect.reset(profile);
        SharedPreferences.Editor editor = prefs.edit();
        for (Feature feature : Feature.values()) {
            editor.remove(feature.key(profile));
        }
        editor.apply();
    }

    void restore() {
        // Keep device defaults for untouched profiles and endpoints.
        if (prefs.contains(PROFILE)) {
            int selected = prefs.getInt(PROFILE, 0);
            if (selected >= 0 && selected < DolbyAudioEffect.PROFILE_COUNT) {
                effect.select(selected);
            }
        }
        for (int profile = 0; profile < DolbyAudioEffect.PROFILE_COUNT; profile++) {
            for (Feature feature : Feature.values()) {
                String key = feature.key(profile);
                if (prefs.contains(key)) {
                    try {
                        effect.setFeature(profile, feature.id, prefs.getBoolean(key, false));
                    } catch (RuntimeException unsupported) {
                        // Restore the other settings even if the audio route changed.
                    }
                }
            }
        }
        if (prefs.contains(ENABLED)) {
            effect.setActive(prefs.getBoolean(ENABLED, false));
        }
    }
}
