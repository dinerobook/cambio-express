// Shared chart.js option presets so every Line/Bar in the SPA picks
// up the same dark tooltip + axis treatment without each route
// re-declaring it. Built around the design-system tokens (matching
// `var(--db-*)` hex values inline because chart.js renders to
// canvas — it can't read CSS variables at runtime).
//
// moneyChartOptions(label) — $-prefixed Y-axis ticks + tooltip
// values. Use on revenue / volume / fees charts.
//
// It returns a fresh object on every call so a per-route
// override (`{ ...moneyChartOptions("Volume"), plugins: {...} }`)
// doesn't mutate other charts.

import type { ChartOptions, ChartType, ScriptableContext, TooltipItem } from "chart.js";
import { drawSpeed } from "./chartMotion";
import { fmtMoney } from "./formatters";

// All Line + Bar charts in the SPA share these options. The
// chart.js type system makes a strict `ChartOptions<"line">` vs.
// `ChartOptions<"bar">` distinction that doesn't matter for these
// presets (the option shape is identical), so the helpers are
// generic over the chart type and consumers pick the variant
// that fits their `<Line>` or `<Bar>` call site.

// chart.js renders into <canvas> so we can't pass ``var(--db-*)``
// directly. Instead, resolve the design-system variables off the
// document at call time. This means a Bar/Line built right after
// the theme flips automatically picks up the new palette; an
// existing chart re-renders on the next state change. The
// fallback hex values match the dark-mode resolved tokens so
// pre-mount or SSR contexts (no ``document``) still look right.
function _resolveToken(name: string, fallback: string): string {
  if (typeof window === "undefined") return fallback;
  const value = getComputedStyle(document.documentElement)
    .getPropertyValue(name)
    .trim();
  return value || fallback;
}

function _tokens() {
  return {
    textMuted:    _resolveToken("--db-text-muted", "#a3a3a3"),
    borderSubtle: _resolveToken("--db-border-subtle", "#1f1f1f"),
    surface2:     _resolveToken("--db-surface-2", "#141414"),
    border:       _resolveToken("--db-border", "#262626"),
    text:         _resolveToken("--db-text", "#f5f5f5"),
  };
}


/** Resolved design-system series colors for chart dataset strokes +
 *  solid slice fills. Canvas can't read ``var(--db-*)`` at runtime, so
 *  resolve them off the document at call time, so a chart built after a
 *  theme flip picks up the new palette. Use these instead of hard-coded
 *  hex on any Line / Bar / Doughnut so the "one saturated accent +
 *  jewel/state seconds" rule holds and nothing drifts off-palette.
 *
 *   - ``accent``   — primary series (neon, darkens in light mode)
 *   - ``info``     — second line/slice
 *   - ``warning``  — amber slice/series
 *   - ``negative`` — red slice/series
 *   - ``neutral``  — muted "other" slice */
export function chartSeries() {
  return {
    accent:   _resolveToken("--db-accent", "#3fff00"),
    info:     _resolveToken("--db-info", "#5ea9ff"),
    warning:  _resolveToken("--db-warning", "#ffb020"),
    negative: _resolveToken("--db-negative", "#ff4d6d"),
    neutral:  _resolveToken("--db-text-muted", "#a3a3a3"),
  };
}


// Fallback RGB triples matching the dark-mode ``--db-<name>-rgb``
// tokens, for pre-mount / SSR contexts with no ``document``.
const _SERIES_RGB_FALLBACK: Record<string, string> = {
  positive: "63, 255, 0",
  info:     "94, 169, 255",
  warning:  "255, 176, 32",
  negative: "255, 77, 109",
};

/** Translucent chart fill built from a design-system
 *  ``--db-<name>-rgb`` triple, so a dataset's fill tracks the palette
 *  instead of hard-coded channel values. ``name`` is one of the
 *  ``-rgb`` token stems (``positive`` is the neon accent fill). */
export function seriesFill(
  name: "positive" | "info" | "warning" | "negative",
  alpha: number,
): string {
  const rgb = _resolveToken(`--db-${name}-rgb`, _SERIES_RGB_FALLBACK[name]);
  return `rgba(${rgb}, ${alpha})`;
}


/** A line's fill that fades out towards the axis. */
export function fadeFill(name: "positive" | "info") {
  return ({ chart }: ScriptableContext<"line">) => {
    const area = chart.chartArea;
    // Before the first layout there is no area to fade over.
    if (!area) return seriesFill(name, 0.1);
    const fade = chart.ctx.createLinearGradient(0, area.top, 0, area.bottom);
    fade.addColorStop(0, seriesFill(name, 0.3));
    fade.addColorStop(1, seriesFill(name, 0));
    return fade;
  };
}

/** A chart draws from the left: each point rises from the axis a little
 *  after the one before it. Pointing at a day answers at once. */
function drawing() {
  const speed = drawSpeed();
  return {
    duration: speed * 0.6,
    easing: "easeOutCubic" as const,
    delay: ({ type, mode, dataIndex, chart }: ScriptableContext<ChartType> & { mode?: string }) => (
      type === "data" && mode === "default"
        ? (speed * 0.4 * dataIndex) / Math.max(chart.data.labels?.length ?? 1, 1)
        : 0
    ),
  };
}


// Shared base: the tick formatter + the tooltip label are the
// preset's.
function baseOptions<T extends ChartType = "line">(
  label: string,
  format: (v: number) => string,
): ChartOptions<T> {
  const t = _tokens();
  return {
    responsive: true,
    maintainAspectRatio: false,
    animation: drawing(),
    // Points only rise and fall: sliding sideways too, a line folds over
    // itself when a period with fewer days is picked.
    animations: { x: { duration: 0, delay: 0 } },
    interaction: {
      // Index mode means a hover anywhere on the X axis lights up
      // every dataset at that index. Better for trend charts than
      // the default "nearest" mode which can leave one dataset
      // unhighlighted when points overlap.
      mode: "index",
      intersect: false,
    },
    plugins: {
      legend: { display: false },
      tooltip: {
        mode: "index",
        intersect: false,
        backgroundColor: t.surface2,
        titleColor: t.text,
        bodyColor: t.text,
        borderColor: t.border,
        borderWidth: 1,
        padding: 10,
        cornerRadius: 8,
        displayColors: false,
        titleFont: { size: 12, weight: 600 },
        bodyFont: { size: 12 },
        callbacks: {
          label: (ctx: TooltipItem<ChartType>) => {
            const y = (ctx.parsed as { y?: number | null }).y ?? 0;
            return `${ctx.dataset.label ?? label}: ${format(y)}`;
          },
        },
      },
    },
    scales: {
      y: {
        beginAtZero: true,
        border: { display: false },
        ticks: {
          color: t.textMuted,
          maxTicksLimit: 5,
          callback: (v: string | number) =>
            format(typeof v === "number" ? v : Number(v)),
        },
        grid: { color: t.borderSubtle },
      },
      x: {
        ticks: {
          color: t.textMuted,
          maxRotation: 0,
          autoSkip: true,
          autoSkipPadding: 12,
        },
        grid: { display: false },
      },
    },
  } as unknown as ChartOptions<T>;
}


/** Chart options preset for monetary series. Y-axis ticks + tooltip
 *  values are `$N,NNN`. `label` is the tooltip series label
 *  (e.g. `"Volume"`, `"Fees"`). */
export function moneyChartOptions<T extends ChartType = "line">(
  label: string,
): ChartOptions<T> {
  return baseOptions<T>(
    label,
    (v) => fmtMoney(v),
  );
}

