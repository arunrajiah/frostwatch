import { Fragment, useMemo, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import {
  AlertTriangle,
  ArrowDown,
  ArrowUp,
  Building2,
  ChevronDown,
  ChevronRight,
  DollarSign,
  HelpCircle,
  Info,
  RefreshCw,
  Wallet,
} from "lucide-react";
import {
  ResponsiveContainer,
  BarChart,
  Bar,
  XAxis,
  YAxis,
  Tooltip,
  Legend,
} from "recharts";
import { format, parseISO } from "date-fns";
import clsx from "clsx";
import { getTeamCosts } from "../api/client";
import type { AttributionMethod, TeamCost } from "../api/client";
import MetricCard from "../components/MetricCard";

const SERIES_COLORS = [
  "#38bdf8",
  "#34d399",
  "#a78bfa",
  "#fbbf24",
  "#f472b6",
  "#22d3ee",
  "#fb923c",
];
const UNASSIGNED = "Unassigned";
const UNASSIGNED_COLOR = "#6b7280";

const METHOD_NOTE: Record<AttributionMethod, string> = {
  attributed:
    "Team spend adds up each member's compute from Snowflake's per-query attribution plus their cloud services credits. Idle warehouse time is not charged to any team.",
  estimated:
    "Compute is estimated: each warehouse's daily credits are split by execution time, then rolled up by team. Grant access to QUERY_ATTRIBUTION_HISTORY for exact figures.",
  mixed:
    "Compute mostly comes from Snowflake's per-query attribution. Days the attribution view has not caught up on yet are estimated from execution time.",
  none: "No warehouse compute in this period: only cloud services credits are shown.",
};

const EXAMPLE = `teams:
  - name: Data Platform
    users: [DBT_SVC, "LOADER_*"]
    daily_budget: 60
  - name: Analytics
    roles: [ANALYST, REPORTER]`;

function usd(n: number) {
  return new Intl.NumberFormat("en-US", {
    style: "currency",
    currency: "USD",
    maximumFractionDigits: n >= 100 ? 0 : 2,
  }).format(n);
}

function credits(n: number) {
  return n >= 100 ? n.toFixed(0) : n.toFixed(2);
}

function colorFor(name: string, i: number) {
  return name === UNASSIGNED
    ? UNASSIGNED_COLOR
    : SERIES_COLORS[i % SERIES_COLORS.length];
}

function Change({ value }: { value: number | null }) {
  if (value === null) return <span className="text-gray-600">n/a</span>;
  const up = value > 0;
  return (
    <span
      className={clsx(
        "inline-flex items-center gap-0.5 tabular-nums",
        up ? "text-red-400" : value < 0 ? "text-green-400" : "text-gray-400",
      )}
    >
      {up ? <ArrowUp size={12} /> : value < 0 ? <ArrowDown size={12} /> : null}
      {Math.abs(value).toFixed(0)}%
    </span>
  );
}

function Budget({ team }: { team: TeamCost }) {
  if (team.pct_of_budget === null)
    return <span className="text-gray-600">None</span>;
  const pct = team.pct_of_budget;
  return (
    <div className="flex items-center gap-2 min-w-[110px]">
      <div className="flex-1 h-1.5 rounded-full bg-gray-700 overflow-hidden">
        <div
          className={clsx(
            "h-full rounded-full",
            pct > 100
              ? "bg-red-400"
              : pct > 80
                ? "bg-amber-400"
                : "bg-green-400",
          )}
          style={{ width: `${Math.min(pct, 100)}%` }}
        />
      </div>
      <span
        className={clsx(
          "text-xs tabular-nums",
          team.over_budget ? "text-red-400" : "text-gray-400",
        )}
      >
        {pct.toFixed(0)}%
      </span>
    </div>
  );
}

function SetupNotice() {
  return (
    <div className="bg-gray-800 rounded-xl border border-gray-700 p-5 space-y-3">
      <div className="flex items-center gap-2 text-gray-200 font-semibold text-sm">
        <Building2 size={16} className="text-frost-400" /> No teams configured
      </div>
      <p className="text-sm text-gray-400">
        Map Snowflake users and roles to teams or cost centers in{" "}
        <code>frostwatch.yaml</code> (or the <code>FROSTWATCH_TEAMS</code>{" "}
        environment variable, as JSON). Patterns may use <code>*</code>{" "}
        wildcards. A user match wins over a role match, and the first matching
        team wins. Until then, all spend is shown as Unassigned.
      </p>
      <pre className="text-xs bg-gray-900 border border-gray-800 rounded-lg p-3 text-gray-300 overflow-x-auto">
        {EXAMPLE}
      </pre>
    </div>
  );
}

export default function Teams() {
  const [days, setDays] = useState(30);
  const [open, setOpen] = useState<string | null>(null);

  const { data, isLoading, isError, error, refetch } = useQuery({
    queryKey: ["teamCosts", days],
    queryFn: () => getTeamCosts(days),
  });

  const chartData = useMemo(
    () => (data?.daily ?? []).map((d) => ({ date: d.date, ...d.credits })),
    [data],
  );

  const configuredTeams = (data?.teams ?? []).filter((t) => t.configured);
  const overBudget = configuredTeams.filter((t) => t.over_budget).length;
  const withBudget = configuredTeams.filter(
    (t) => t.period_budget !== null,
  ).length;
  const unassignedPct =
    data && data.total_credits > 0
      ? (data.unassigned_credits / data.total_credits) * 100
      : 0;
  const hasSpend = (data?.total_credits ?? 0) > 0;

  const btnCls = (active: boolean) =>
    `px-3 py-1.5 rounded-lg text-sm font-medium transition-colors duration-150 ${
      active
        ? "bg-frost-500/20 text-frost-400 border border-frost-500/30"
        : "bg-gray-800 text-gray-400 border border-gray-700 hover:border-gray-600 hover:text-gray-200"
    }`;

  return (
    <div className="p-6 space-y-5">
      {/* Header */}
      <div className="flex items-center justify-between flex-wrap gap-4">
        <div>
          <h1 className="text-2xl font-bold text-white">Teams</h1>
          <p className="text-sm text-gray-500 mt-0.5">
            Spend by team or cost center
          </p>
        </div>
        <div className="flex items-center gap-3">
          <div className="flex items-center gap-1 bg-gray-900 rounded-lg p-1 border border-gray-800">
            {[7, 14, 30].map((d) => (
              <button
                key={d}
                onClick={() => setDays(d)}
                className={btnCls(days === d)}
              >
                {d}d
              </button>
            ))}
          </div>
          <button
            onClick={() => refetch()}
            className="flex items-center gap-2 px-3 py-1.5 rounded-lg text-sm text-gray-400 hover:text-gray-200 hover:bg-gray-800 transition-colors"
          >
            <RefreshCw size={14} /> Refresh
          </button>
        </div>
      </div>

      {isError && (
        <div className="flex flex-col items-center justify-center py-20 gap-4">
          <AlertTriangle size={40} className="text-red-400" />
          <p className="text-lg font-medium text-gray-200">
            Failed to load team costs
          </p>
          <p className="text-sm text-gray-500">{(error as Error)?.message}</p>
        </div>
      )}

      {!isError && (
        <>
          {data && !data.configured && <SetupNotice />}

          {/* Metric cards */}
          <div className="grid grid-cols-1 sm:grid-cols-2 xl:grid-cols-4 gap-4">
            <MetricCard
              title="Spend by teams"
              value={
                data ? usd(data.total_cost_usd - data.unassigned_cost_usd) : ""
              }
              subtitle={
                data
                  ? `of ${usd(data.total_cost_usd)} user spend in ${days} days`
                  : undefined
              }
              icon={<DollarSign size={18} />}
              loading={isLoading}
            />
            <MetricCard
              title="Teams"
              value={configuredTeams.length}
              subtitle={
                configuredTeams.length
                  ? `${configuredTeams.filter((t) => t.credits > 0).length} with spend`
                  : "None configured"
              }
              icon={<Building2 size={18} />}
              loading={isLoading}
            />
            <MetricCard
              title="Unassigned"
              value={data ? usd(data.unassigned_cost_usd) : ""}
              subtitle={
                hasSpend
                  ? `${unassignedPct.toFixed(0)}% of user spend matches no team`
                  : undefined
              }
              icon={<HelpCircle size={18} />}
              loading={isLoading}
            />
            <MetricCard
              title="Over budget"
              value={withBudget ? `${overBudget} of ${withBudget}` : "None"}
              subtitle={
                withBudget
                  ? "teams with a daily budget"
                  : "Set daily_budget on a team"
              }
              icon={<Wallet size={18} />}
              loading={isLoading}
            />
          </div>

          {data && hasSpend && (
            <div className="flex items-start gap-2 px-4 py-3 rounded-lg border border-gray-800 bg-gray-900 text-xs text-gray-400">
              <Info size={14} className="mt-0.5 flex-shrink-0 text-frost-400" />
              <span>{METHOD_NOTE[data.method]}</span>
            </div>
          )}

          {/* Daily stacked chart */}
          {data && hasSpend && data.series_teams.length > 0 && (
            <div className="bg-gray-800 rounded-xl border border-gray-700 p-5">
              <h2 className="text-sm font-semibold text-gray-200 mb-4">
                Daily credits by team
              </h2>
              <div className="h-72">
                <ResponsiveContainer width="100%" height="100%">
                  <BarChart data={chartData}>
                    <XAxis
                      dataKey="date"
                      tickFormatter={(v: string) =>
                        format(parseISO(v), "MMM d")
                      }
                      stroke="#6b7280"
                      fontSize={11}
                    />
                    <YAxis stroke="#6b7280" fontSize={11} width={45} />
                    <Tooltip
                      contentStyle={{
                        background: "#111827",
                        border: "1px solid #374151",
                        borderRadius: 8,
                      }}
                      labelFormatter={(v) =>
                        format(parseISO(String(v)), "EEE MMM d")
                      }
                      formatter={(v: number, name: string) => [
                        `${credits(v)} credits`,
                        name,
                      ]}
                    />
                    <Legend wrapperStyle={{ fontSize: 12 }} />
                    {data.series_teams.map((name, i) => (
                      <Bar
                        key={name}
                        dataKey={name}
                        stackId="teams"
                        fill={colorFor(name, i)}
                      />
                    ))}
                  </BarChart>
                </ResponsiveContainer>
              </div>
            </div>
          )}

          {/* Table */}
          {data && data.teams.length > 0 && hasSpend && (
            <div className="bg-gray-800 rounded-xl border border-gray-700 overflow-x-auto">
              <table className="w-full text-sm">
                <thead className="text-xs text-gray-400 border-b border-gray-700">
                  <tr>
                    <th className="px-4 py-3 font-medium text-left">Team</th>
                    <th className="px-4 py-3 font-medium text-right">Cost</th>
                    <th className="px-4 py-3 font-medium text-right">Share</th>
                    <th className="px-4 py-3 font-medium text-right">
                      Queries
                    </th>
                    <th className="px-4 py-3 font-medium text-right">
                      Members
                    </th>
                    {data.has_previous_period && (
                      <th className="px-4 py-3 font-medium text-right">
                        vs prior {days}d
                      </th>
                    )}
                    <th className="px-4 py-3 font-medium text-left">Budget</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-gray-700/60">
                  {data.teams.map((t, i) => {
                    const expanded = open === t.name;
                    const color = colorFor(
                      t.name,
                      data.series_teams.indexOf(t.name) >= 0
                        ? data.series_teams.indexOf(t.name)
                        : i,
                    );
                    return (
                      <Fragment key={t.name}>
                        <tr
                          onClick={() => setOpen(expanded ? null : t.name)}
                          className={clsx(
                            "cursor-pointer transition-colors",
                            expanded
                              ? "bg-frost-500/10"
                              : "hover:bg-gray-700/40",
                          )}
                        >
                          <td className="px-4 py-3 font-medium text-gray-200">
                            <span className="inline-flex items-center gap-2">
                              {expanded ? (
                                <ChevronDown
                                  size={14}
                                  className="text-gray-500"
                                />
                              ) : (
                                <ChevronRight
                                  size={14}
                                  className="text-gray-500"
                                />
                              )}
                              <span
                                className="w-2.5 h-2.5 rounded-sm"
                                style={{ background: color }}
                              />
                              <span
                                className={clsx(
                                  !t.configured && "text-gray-400 italic",
                                )}
                              >
                                {t.name}
                              </span>
                            </span>
                          </td>
                          <td className="px-4 py-3 text-right tabular-nums text-gray-200">
                            {usd(t.cost_usd)}
                            <div className="text-xs text-gray-500">
                              {credits(t.credits)} cr
                            </div>
                          </td>
                          <td className="px-4 py-3 text-right tabular-nums text-gray-400">
                            {t.pct_of_total.toFixed(1)}%
                          </td>
                          <td className="px-4 py-3 text-right tabular-nums text-gray-400">
                            {t.query_count.toLocaleString()}
                          </td>
                          <td className="px-4 py-3 text-right tabular-nums text-gray-400">
                            {t.member_count}
                          </td>
                          {data.has_previous_period && (
                            <td className="px-4 py-3 text-right">
                              <Change value={t.change_pct} />
                            </td>
                          )}
                          <td className="px-4 py-3">
                            <Budget team={t} />
                          </td>
                        </tr>
                        {expanded && (
                          <tr className="bg-gray-900/40">
                            <td
                              colSpan={data.has_previous_period ? 7 : 6}
                              className="px-4 py-4"
                            >
                              {t.members.length === 0 ? (
                                <p className="text-sm text-gray-500 pl-6">
                                  No spend from this team in the period.
                                </p>
                              ) : (
                                <div className="pl-6 max-w-xl space-y-2">
                                  <p className="text-xs text-gray-500">
                                    Top members
                                    {t.member_count > t.members.length &&
                                      ` (${t.members.length} of ${t.member_count})`}
                                  </p>
                                  {t.members.map((m) => (
                                    <div key={m.user_name}>
                                      <div className="flex justify-between text-sm">
                                        <span className="text-gray-300">
                                          {m.user_name}
                                        </span>
                                        <span className="text-gray-400 tabular-nums">
                                          {usd(m.cost_usd)} ·{" "}
                                          {m.pct_of_team.toFixed(0)}%
                                        </span>
                                      </div>
                                      <div className="mt-1 h-1.5 rounded-full bg-gray-700 overflow-hidden">
                                        <div
                                          className="h-full rounded-full"
                                          style={{
                                            width: `${m.pct_of_team}%`,
                                            background: color,
                                          }}
                                        />
                                      </div>
                                    </div>
                                  ))}
                                </div>
                              )}
                            </td>
                          </tr>
                        )}
                      </Fragment>
                    );
                  })}
                </tbody>
              </table>
            </div>
          )}

          {data && !hasSpend && (
            <div className="text-center py-16 text-gray-500">
              <Building2 size={40} className="mx-auto mb-3 opacity-30" />
              <p className="text-sm">
                No user activity for this period. Run a sync to load it.
              </p>
            </div>
          )}
        </>
      )}
    </div>
  );
}
