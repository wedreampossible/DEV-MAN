package org.devman.fieldops;

import android.content.Context;
import android.graphics.Canvas;
import android.graphics.Color;
import android.graphics.Paint;
import android.graphics.Path;
import android.graphics.RectF;
import android.view.View;

import java.util.Locale;

/**
 * Custom Dark-Slate / Emerald Hardware-Accelerated Android Canvas Visualizations:
 *   1. FullSpectrumRadarView — 8-band 0.5 MHz HF -> 5.8 GHz Wi-Fi 6 Unified Activity Chart
 *   2. BandTraceView         — Wideband RTL-SDR Blog V4 rtl_power & 2.4 GHz 14-Ch OTG Spectrum Chart
 */
public final class SpectrumViews {

    public static final class FullSpectrumRadarView extends View {
        private final Paint bgPaint = new Paint(Paint.ANTI_ALIAS_FLAG);
        private final Paint gridPaint = new Paint(Paint.ANTI_ALIAS_FLAG);
        private final Paint barPaint = new Paint(Paint.ANTI_ALIAS_FLAG);
        private final Paint textPaint = new Paint(Paint.ANTI_ALIAS_FLAG);
        private final RectF rect = new RectF();

        private final String[] labelsTop = new String[]{
                "HF", "VHF", "ISM", "LoRa",
                "ADS-B", "Wi-Fi", "BT5.3", "WiFi 6"
        };
        private final String[] labelsSub = new String[]{
                "0.5-30M", "88-163M", "433/915", "906.9M",
                "1090M", "2.4G", "Zigbee", "5/6G"
        };
        private final int[] colors = new int[]{
                Color.rgb(87, 184, 245), Color.rgb(82, 229, 199), Color.rgb(162, 142, 250), Color.rgb(246, 185, 80),
                Color.rgb(98, 214, 245), Color.rgb(82, 229, 199), Color.rgb(128, 174, 255), Color.rgb(242, 133, 194)
        };
        private final int[] levels = new int[]{0, 0, 0, 0, 0, 20, 20, 15};
        private final String[] badges = new String[]{
                "Off", "Off", "Off", "Off", "Off", "Ready", "Ready", "Ready"
        };
        private String headline = "FULL-SPECTRUM RF RADAR (500 kHz HF → 5.8 GHz Wi-Fi 6)";

        public FullSpectrumRadarView(Context ctx) {
            super(ctx);
            bgPaint.setColor(Color.rgb(11, 17, 26));
            gridPaint.setColor(Color.argb(95, 58, 84, 114));
            gridPaint.setStrokeWidth(1.5f);
            textPaint.setColor(Color.rgb(222, 236, 250));
        }

        private static String compactBadge(String raw) {
            if (raw == null || raw.isEmpty()) return "";
            String s = raw.trim();
            if ("Unplugged".equalsIgnoreCase(s)) return "Off";
            if (s.contains("Live")) return "LIVE";
            if (s.startsWith("V4 HF")) return "HF OK";
            if (s.startsWith("V4 VHF")) return "VHF OK";
            if (s.startsWith("ISM")) return "ISM OK";
            if (s.startsWith("1090M")) return "1090M";
            return s.length() > 7 ? s.substring(0, 7) : s;
        }

        public void updateBand(int idx, int pct, String badge) {
            if (idx >= 0 && idx < levels.length) {
                levels[idx] = Math.max(0, Math.min(100, pct));
                badges[idx] = compactBadge(badge);
                postInvalidate();
            }
        }

        public void setHeadline(String h) {
            this.headline = h;
            postInvalidate();
        }

        @Override
        protected void onDraw(Canvas c) {
            super.onDraw(c);
            float w = getWidth();
            float h = getHeight();
            c.drawRect(0, 0, w, h, bgPaint);

            float density = getResources().getDisplayMetrics().density;
            float padL = 8 * density;
            float padR = 8 * density;
            float padT = 24 * density;
            float padB = 31 * density;
            float cw = Math.max(80, w - padL - padR);
            float ch = Math.max(46, h - padT - padB);

            textPaint.setTextAlign(Paint.Align.LEFT);
            textPaint.setTextSize(11.2f * density);
            textPaint.setColor(Color.rgb(125, 243, 218));
            c.drawText(headline, padL, 16 * density, textPaint);

            for (int i = 0; i < 4; i++) {
                float gy = padT + ch * (i / 3.0f);
                c.drawLine(padL, gy, padL + cw, gy, gridPaint);
            }

            float colW = cw / labelsTop.length;
            textPaint.setTextAlign(Paint.Align.CENTER);
            for (int i = 0; i < labelsTop.length; i++) {
                float bx = padL + i * colW + 3 * density;
                float bw = Math.max(10 * density, colW - 6 * density);
                float cx = bx + bw / 2f;
                int pct = levels[i];
                float bh = (pct > 0) ? (ch * Math.max(8, pct) / 100.0f) : (3 * density);
                float by = padT + ch - bh;

                barPaint.setColor(pct > 0 ? colors[i] : Color.argb(90, 80, 92, 110));
                rect.set(bx, by, bx + bw, padT + ch);
                c.drawRoundRect(rect, 4 * density, 4 * density, barPaint);

                textPaint.setTextSize(7.8f * density);
                textPaint.setColor(pct > 0 ? Color.rgb(235, 244, 255) : Color.rgb(130, 148, 170));
                c.drawText(compactBadge(badges[i]), cx, Math.max(padT + 8 * density, by - 3 * density), textPaint);

                textPaint.setTextSize(8.2f * density);
                textPaint.setColor(Color.rgb(200, 218, 238));
                c.drawText(labelsTop[i], cx, padT + ch + 12 * density, textPaint);

                textPaint.setTextSize(7.2f * density);
                textPaint.setColor(Color.rgb(142, 166, 194));
                c.drawText(labelsSub[i], cx, padT + ch + 22 * density, textPaint);
            }
            textPaint.setTextAlign(Paint.Align.LEFT);
        }
    }

    public static final class BandTraceView extends View {
        private final Paint bgPaint = new Paint(Paint.ANTI_ALIAS_FLAG);
        private final Paint tracePaint = new Paint(Paint.ANTI_ALIAS_FLAG);
        private final Paint textPaint = new Paint(Paint.ANTI_ALIAS_FLAG);
        private final Path path = new Path();

        private float[] values = new float[0];
        private String title = "Spectrum Mapper — Tap Sweep or OTG 2.4 GHz Ch 1-14";

        public BandTraceView(Context ctx) {
            super(ctx);
            bgPaint.setColor(Color.rgb(11, 17, 26));
            tracePaint.setColor(Color.rgb(82, 229, 199));
            tracePaint.setStyle(Paint.Style.STROKE);
            tracePaint.setStrokeWidth(3.0f);
            textPaint.setColor(Color.rgb(215, 232, 248));
        }

        public void setTrace(String title, float[] dbValues) {
            this.title = title;
            this.values = dbValues != null ? dbValues : new float[0];
            postInvalidate();
        }

        @Override
        protected void onDraw(Canvas c) {
            super.onDraw(c);
            float w = getWidth();
            float h = getHeight();
            c.drawRect(0, 0, w, h, bgPaint);
            float d = getResources().getDisplayMetrics().density;

            textPaint.setTextSize(11 * d);
            c.drawText(title, 10 * d, 16 * d, textPaint);

            if (values.length < 2) {
                textPaint.setColor(Color.rgb(140, 165, 192));
                c.drawText("Ready for RTL-SDR Blog V4 rtl_power or LILYGO T-Dongle-S3 OTG Spectrum.", 12 * d, h / 2f, textPaint);
                return;
            }

            float min = Float.MAX_VALUE;
            float max = -Float.MAX_VALUE;
            for (float v : values) {
                if (v < min) min = v;
                if (v > max) max = v;
            }
            if (max - min < 3f) max = min + 3f;

            float padL = 12 * d, padR = 12 * d, padT = 24 * d, padB = 14 * d;
            float pw = Math.max(40, w - padL - padR);
            float ph = Math.max(30, h - padT - padB);

            path.reset();
            for (int i = 0; i < values.length; i++) {
                float x = padL + pw * (i / (float) (values.length - 1));
                float y = padT + ph * (1.0f - (values[i] - min) / (max - min));
                if (i == 0) path.moveTo(x, y);
                else path.lineTo(x, y);
            }
            c.drawPath(path, tracePaint);

            textPaint.setColor(Color.rgb(246, 185, 80));
            textPaint.setTextSize(9.5f * d);
            c.drawText(String.format(Locale.US, "Floor %.1f dB | Peak %.1f dB (%d bins)", min, max, values.length), padL, h - 4 * d, textPaint);
        }
    }
}
