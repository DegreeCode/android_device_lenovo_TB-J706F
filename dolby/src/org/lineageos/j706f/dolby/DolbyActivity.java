// SPDX-License-Identifier: Apache-2.0
package org.lineageos.j706f.dolby;

import android.app.Activity;
import android.app.AlertDialog;
import android.os.Bundle;
import android.view.View;
import android.widget.Button;
import android.widget.LinearLayout;
import android.widget.RadioButton;
import android.widget.RadioGroup;
import android.widget.ScrollView;
import android.widget.Switch;
import android.widget.TextView;

import java.util.EnumMap;
import java.util.function.Consumer;

import org.lineageos.j706f.dolby.DolbyController.Feature;

public final class DolbyActivity extends Activity {
    private final EnumMap<Feature, Switch> switches = new EnumMap<>(Feature.class);
    private Switch master;
    private LinearLayout settings;
    private RadioGroup profiles;
    private TextView unavailable;
    private Button retry;
    private int profile;
    private int generation;
    private boolean refreshing;

    @Override
    protected void onCreate(Bundle savedInstanceState) {
        super.onCreate(savedInstanceState);
        if (getActionBar() != null) {
            getActionBar().setDisplayHomeAsUpEnabled(true);
        }

        ScrollView scroll = new ScrollView(this);
        scroll.setFitsSystemWindows(true);
        LinearLayout content = new LinearLayout(this);
        content.setOrientation(LinearLayout.VERTICAL);
        int padding = dp(24);
        content.setPadding(padding, padding, padding, padding);
        scroll.addView(content);
        setContentView(scroll);

        master = addSwitch(content, R.string.dolby_enable);
        master.setOnCheckedChangeListener((button, enabled) -> {
            if (!refreshing) {
                update(controller -> controller.setActive(enabled));
            }
        });
        unavailable = new TextView(this);
        unavailable.setText(R.string.dolby_unavailable);
        content.addView(unavailable);
        retry = new Button(this);
        retry.setText(R.string.dolby_retry);
        retry.setOnClickListener(v -> update(null));
        content.addView(retry);

        settings = new LinearLayout(this);
        settings.setOrientation(LinearLayout.VERTICAL);
        content.addView(settings);
        addHeading(R.string.dolby_profile);
        profiles = new RadioGroup(this);
        settings.addView(profiles);
        String[] labels = getResources().getStringArray(R.array.dolby_profiles);
        for (String label : labels) {
            int id = profiles.getChildCount();
            RadioButton button = new RadioButton(this);
            button.setId(View.generateViewId());
            button.setText(label);
            button.setMinHeight(dp(48));
            button.setOnClickListener(v -> update(controller -> controller.select(id)));
            profiles.addView(button);
        }

        addHeading(R.string.dolby_effects);
        for (Feature feature : Feature.values()) {
            Switch control = addSwitch(settings, feature.label);
            switches.put(feature, control);
            control.setOnCheckedChangeListener((button, enabled) -> {
                if (!refreshing) {
                    int selected = profile;
                    update(controller -> controller.setFeature(selected, feature, enabled));
                }
            });
        }

        Button reset = new Button(this);
        reset.setText(R.string.dolby_reset);
        reset.setOnClickListener(v -> {
            int selected = profile;
            new AlertDialog.Builder(this)
                    .setMessage(R.string.dolby_reset_message)
                    .setNegativeButton(android.R.string.cancel, null)
                    .setPositiveButton(R.string.dolby_reset,
                            (dialog, which) -> update(controller -> controller.reset(selected)))
                    .show();
        });
        settings.addView(reset);
    }

    private int dp(int value) {
        return Math.round(value * getResources().getDisplayMetrics().density);
    }

    private Switch addSwitch(LinearLayout parent, int label) {
        Switch control = new Switch(this);
        control.setText(label);
        control.setMinHeight(dp(56));
        parent.addView(control);
        return control;
    }

    private void addHeading(int label) {
        TextView title = new TextView(this);
        title.setText(label);
        title.setTextAppearance(android.R.style.TextAppearance_Material_Subhead);
        title.setPadding(0, dp(16), 0, dp(8));
        title.setAccessibilityHeading(true);
        settings.addView(title);
    }

    @Override
    public boolean onNavigateUp() {
        finish();
        return true;
    }

    @Override
    protected void onResume() {
        super.onResume();
        update(null);
    }

    private void update(Consumer<DolbyController> action) {
        int request = ++generation;
        // Handle both taps and drags, but never write a value back while rendering it.
        refreshing = true;
        master.setEnabled(false);
        retry.setVisibility(View.GONE);
        unavailable.setVisibility(View.GONE);
        settings.setVisibility(View.INVISIBLE);
        DolbyController.run(this, action, true, state -> {
            if (request != generation || isFinishing() || isDestroyed()) {
                return;
            }
            master.setEnabled(state != null);
            master.setChecked(state != null && state.enabled);
            if (state == null) {
                unavailable.setVisibility(View.VISIBLE);
                retry.setVisibility(View.VISIBLE);
            }
            if (state == null || !state.enabled) {
                settings.setVisibility(View.GONE);
                refreshing = false;
                return;
            }
            profile = state.profile;
            profiles.check(profiles.getChildAt(profile).getId());
            switches.forEach((feature, control) -> {
                control.setEnabled(state.features.containsKey(feature));
                control.setChecked(Boolean.TRUE.equals(state.features.get(feature)));
            });
            settings.setVisibility(View.VISIBLE);
            refreshing = false;
        });
    }
}
