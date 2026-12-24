import React from 'react';
import {
  Bar,
  BarChart,
  CartesianGrid,
  Cell,
  LabelList,
  Pie,
  PieChart,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from 'recharts';

type ChartRow = Record<string, unknown>;

interface RechartsChartProps {
  chartType: 'bar' | 'donut';
  rows: ChartRow[];
  labelKey: string;
  valueKey: string;
}

const colors = ['#18181b', '#3f3f46', '#71717a', '#a1a1aa', '#d4d4d8'];
const formatValue = (value: unknown) =>
  typeof value === 'number' ? value.toLocaleString() : String(value ?? '');

const RechartsChart: React.FC<RechartsChartProps> = ({ chartType, rows, labelKey, valueKey }) => {
  const values = rows.map((row) => Number(row[valueKey]));
  const total = values.reduce((sum, value) => sum + value, 0);

  if (chartType === 'donut') {
    return (
      <div className="grid h-full min-w-0 grid-cols-1 items-center gap-5 sm:grid-cols-2">
        <div className="relative h-64 min-w-0">
          <ResponsiveContainer width="100%" height="100%">
            <PieChart>
              <Pie
                data={rows}
                dataKey={valueKey}
                nameKey={labelKey}
                innerRadius="62%"
                outerRadius="86%"
                paddingAngle={2}
                stroke="#ffffff"
                strokeWidth={2}
              >
                {rows.map((row, index) => (
                  <Cell key={`${String(row[labelKey])}-${index}`} fill={colors[index % colors.length]} />
                ))}
              </Pie>
              <Tooltip formatter={formatValue} />
            </PieChart>
          </ResponsiveContainer>
          <div className="pointer-events-none absolute inset-0 flex items-center justify-center">
            <div className="text-center">
              <p className="text-xl font-semibold text-zinc-900">{total.toLocaleString()}</p>
              <p className="text-[9px] text-zinc-500">Công việc</p>
            </div>
          </div>
        </div>
        <ul className="space-y-3">
          {rows.map((row, index) => (
            <li key={`${String(row[labelKey])}-${index}`} className="flex items-center justify-between gap-3 text-xs">
              <span className="flex min-w-0 items-center gap-2 text-zinc-600">
                <span className="h-2.5 w-2.5 shrink-0 rounded-full" style={{ backgroundColor: colors[index % colors.length] }} />
                <span className="truncate">{String(row[labelKey])}</span>
              </span>
              <span className="font-medium tabular-nums text-zinc-900">{Number(row[valueKey]).toLocaleString()}</span>
            </li>
          ))}
        </ul>
      </div>
    );
  }

  return (
    <div className="h-64 min-w-0">
      <ResponsiveContainer width="100%" height="100%">
        <BarChart data={rows} margin={{ top: 20, right: 8, left: -18, bottom: 30 }}>
          <CartesianGrid vertical={false} stroke="#e4e4e7" strokeDasharray="3 4" />
          <XAxis
            dataKey={labelKey}
            interval={0}
            angle={-30}
            textAnchor="end"
            height={48}
            tickLine={false}
            axisLine={false}
            tick={{ fill: '#71717a', fontSize: 10 }}
          />
          <YAxis
            allowDecimals={false}
            tickLine={false}
            axisLine={false}
            tick={{ fill: '#71717a', fontSize: 10 }}
            tickFormatter={formatValue}
          />
          <Tooltip formatter={formatValue} />
          <Bar dataKey={valueKey} radius={[6, 6, 0, 0]} maxBarSize={48}>
            <LabelList dataKey={valueKey} position="top" formatter={formatValue} fill="#3f3f46" />
            {rows.map((row, index) => (
              <Cell key={`${String(row[labelKey])}-${index}`} fill={colors[index % colors.length]} />
            ))}
          </Bar>
        </BarChart>
      </ResponsiveContainer>
    </div>
  );
};

export default RechartsChart;
