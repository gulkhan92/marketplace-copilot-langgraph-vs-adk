import { BarChart, BoxplotChart, FunnelChart, HeatmapChart, LineChart, PieChart, ScatterChart, TreemapChart } from "echarts/charts";
import {
  AriaComponent,
  DatasetComponent,
  GridComponent,
  LegendComponent,
  MarkAreaComponent,
  MarkLineComponent,
  MarkPointComponent,
  TooltipComponent,
  TransformComponent,
  VisualMapComponent,
} from "echarts/components";
import * as echarts from "echarts/core";
import { SVGRenderer } from "echarts/renderers";
import ReactEChartsCore from "echarts-for-react/lib/core";
import { useEffect, useRef } from "react";

echarts.use([
  BarChart,
  BoxplotChart,
  FunnelChart,
  HeatmapChart,
  LineChart,
  PieChart,
  ScatterChart,
  TreemapChart,
  AriaComponent,
  DatasetComponent,
  GridComponent,
  LegendComponent,
  MarkAreaComponent,
  MarkLineComponent,
  MarkPointComponent,
  TooltipComponent,
  TransformComponent,
  VisualMapComponent,
  SVGRenderer,
]);

type Props = {
  option: object;
  height: number;
  label: string;
  /** Called with the chart's root element once rendered, for the PNG download. */
  onElement?: (element: HTMLElement | null) => void;
  onEvents?: Record<string, (params: unknown) => void>;
};

/**
 * One ECharts chart on the SVG renderer in a box of fixed height, so the page does not shift while
 * it loads. This module is loaded lazily (see ChartCard): the chart library stays out of the entry chunk.
 */
export default function AppChart({ option, height, label, onElement, onEvents }: Props) {
  const box = useRef<HTMLDivElement>(null);
  useEffect(() => {
    onElement?.(box.current);
    return () => onElement?.(null);
  }, [onElement]);
  return (
    <div ref={box} role="img" aria-label={label} style={{ height }} className="overflow-hidden" data-chart>
      <ReactEChartsCore echarts={echarts} option={option} opts={{ renderer: "svg" }} style={{ height }} notMerge lazyUpdate onEvents={onEvents} />
    </div>
  );
}
