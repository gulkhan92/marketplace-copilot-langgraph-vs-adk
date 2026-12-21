import { BarChart, RadarChart } from "echarts/charts";
import { AriaComponent, GridComponent, LegendComponent, RadarComponent, TitleComponent, TooltipComponent, DatasetComponent, TransformComponent } from "echarts/components";
import * as echarts from "echarts/core";
import { SVGRenderer } from "echarts/renderers";
import ReactEChartsCore from "echarts-for-react/lib/core";

echarts.use([
  BarChart,
  RadarChart,
  AriaComponent,
  GridComponent,
  LegendComponent,
  RadarComponent,
  TitleComponent,
  TooltipComponent,
  DatasetComponent,
  TransformComponent,
  SVGRenderer,
]);

/**
 * An ECharts chart on the SVG renderer, in a box of fixed height so the page does not shift.
 * This module is loaded lazily (see LazyChart) so the chart library stays out of the main bundle.
 */
export default function Chart({ option, height = 360, label }: { option: object; height?: number; label: string }) {
  return (
    <div role="img" aria-label={label} style={{ height }}>
      <ReactEChartsCore echarts={echarts} option={option} opts={{ renderer: "svg" }} style={{ height }} notMerge lazyUpdate />
    </div>
  );
}
