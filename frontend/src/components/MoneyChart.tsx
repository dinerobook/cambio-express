import {
  BarElement, CategoryScale, Chart as ChartJS, Filler, LinearScale, LineElement,
  PointElement, Tooltip,
} from "chart.js";
import { Bar, Line } from "react-chartjs-2";

import { chartSeries, fadeFill, moneyChartOptions } from "../lib/chartOptions";
import { useSeen } from "../lib/chartMotion";
import { useTheme } from "../lib/theme";

ChartJS.register(
  BarElement, CategoryScale, LinearScale, PointElement, LineElement, Filler, Tooltip,
);

/** Money over time, drawn one way everywhere: a smooth line over a fill
 *  that fades out, or one bar a month with a loss in the loss colour. */
export function MoneyChart({
  label, name, labels, data, previous, bars = false, height = "16rem",
}: {
  /** What the chart shows, for a screen reader. */
  label: string;
  /** Before the amount when a day is pointed at ("Sales"). */
  name: string;
  labels: string[];
  /** Null: nothing is known for it, so nothing is drawn. */
  data: (number | null)[];
  /** An earlier run to compare with: a grey dashed line. */
  previous?: { name: string; data: (number | null)[] } | null;
  bars?: boolean;
  height?: string;
}) {
  // The canvas cannot read a CSS variable: a change of theme draws it
  // again with the other theme's colours.
  useTheme();
  const colors = chartSeries();
  const [box, seen] = useSeen<HTMLDivElement>();
  return (
    <div ref={box} role="img" aria-label={label} style={{ position: "relative", height, minWidth: 0 }}>
      {!seen ? null : bars ? (
        <Bar
          data={{
            labels,
            datasets: [{
              label: name, data, borderRadius: 6, maxBarThickness: 46,
              backgroundColor: data.map((v) => (v != null && v < 0 ? colors.negative : colors.accent)),
            }],
          }}
          options={moneyChartOptions<"bar">(name)}
        />
      ) : (
        <Line
          data={{
            labels,
            datasets: [
              ...(previous ? [{
                label: previous.name, data: previous.data, borderColor: colors.neutral,
                borderDash: [6, 4], fill: false, borderWidth: 2, pointRadius: 0,
                cubicInterpolationMode: "monotone" as const,
              }] : []),
              {
                label: name, data, borderColor: colors.accent,
                backgroundColor: fadeFill("positive"), fill: true,
                borderWidth: 2.5, pointRadius: 0, pointHoverRadius: 5,
                pointHoverBackgroundColor: colors.accent,
                // Smooth, and never above or below the days it joins.
                cubicInterpolationMode: "monotone" as const,
              },
            ],
          }}
          options={moneyChartOptions(name)}
        />
      )}
    </div>
  );
}
