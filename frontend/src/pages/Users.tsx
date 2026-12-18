import { useMemo, useState } from 'react';
import { useQuery } from '@tanstack/react-query';
import {
  AlertTriangle,
  ArrowDown,
  ArrowUp,
  Coffee,
  DollarSign,
  Info,
  RefreshCw,
  Users as UsersIcon,
  Zap,
} from 'lucide-react';
import {
  ResponsiveContainer,
  BarChart,
  Bar,
  XAxis,
  YAxis,
  Tooltip,
  Legend,
} from 'recharts';
import { format, parseISO } from 'date-fns';
import clsx from 'clsx';
import { getUserCosts, getUserDetail } from '../api/client';
import type { AttributionMethod, UserCost } from '../api/client';
import MetricCard from '../components/MetricCard';

const SERIES_COLORS = ['#38bdf8', '#34d399', '#a78bfa', '#fbbf24', '#f472b6', '#22d3ee'];
const OTHER_COLOR = '#6b7280';

const METHOD_NOTE: Record<AttributionMethod, string> = {
  attributed:
    "Compute comes from Snowflake's own per-query attribution (QUERY_ATTRIBUTION_HISTORY). Warehouse time when nothing was running is shown as idle, not charged to anyone.",
  estimated:
    "Compute is estimated: each warehouse's daily credits are split across users by execution time. Grant access to QUERY_ATTRIBUTION_HISTORY for exact figures and a separate idle total.",
  mixed:
    "Compute mostly comes from Snowflake's per-query attribution. Days the attribution view has not caught up on yet are estimated from execution time.",
  none: 'No warehouse compute in this period: only cloud services credits are shown.',
};

type SortKey = 'credits' | 'query_count' | 'execution_hours' | 'change_pct' | 'user_name';

function usd(n: number) {
  return new Intl.NumberFormat('en-US', {
    style: 'currency',
    currency: 'USD',
    maximumFractionDigits: n >= 100 ? 0 : 2,
  }).format(n);
}

function credits(n: number) {
  return n >= 100 ? n.toFixed(0) : n.toFixed(2);
}

function Change({ value }: { value: number | null }) {
  if (value === null) return <span className="text-gray-600">n/a</span>;
  const up = value > 0;
  return (
    <span
      className={clsx(
        'inline-flex items-center gap-0.5 tabular-nums',
        up ? 'text-red-400' : value < 0 ? 'text-green-400' : 'text-gray-400'
      )}
    >
      {up ? <ArrowUp size={12} /> : value < 0 ? <ArrowDown size={12} /> : null}
      {Math.abs(value).toFixed(0)}%
    </span>
  );
}

function Budget({ user }: { user: UserCost }) {
  if (user.pct_of_budget === null) return <span className="text-gray-600">None</span>;
  const pct = user.pct_of_budget;
  return (
    <div className="flex items-center gap-2 min-w-[110px]">
      <div className="flex-1 h-1.5 rounded-full bg-gray-700 overflow-hidden">
        <div
          className={clsx(
            'h-full rounded-full',
            pct > 100 ? 'bg-red-400' : pct > 80 ? 'bg-amber-400' : 'bg-green-400'
          )}
          style={{ width: `${Math.min(pct, 100)}%` }}
        />
      </div>
      <span
        className={clsx('text-xs tabular-nums', user.over_budget ? 'text-red-400' : 'text-gray-400')}
      >
        {pct.toFixed(0)}%
      </span>
    </div>
  );
}

function UserDetailPanel({ name, days }: { name: string; days: number }) {
  const { data, isLoading, isError, error } = useQuery({
    queryKey: ['userDetail', name, days],
    queryFn: () => getUserDetail(name, days),
  });

  if (isLoading) {
    return <div className="h-64 bg-gray-800 rounded-xl border border-gray-700 animate-pulse" />;
  }
  if (isError || !data) {
    return (
      <div className="p-5 rounded-xl border border-gray-700 bg-gray-800 text-sm text-gray-400">
        Could not load {name}: {(error as Error)?.message}
      </div>
    );
  }

  return (
    <div className="grid grid-cols-1 xl:grid-cols-3 gap-4">
      <div className="xl:col-span-2 bg-gray-800 rounded-xl border border-gray-700 p-5">
        <h3 className="text-sm font-semibold text-gray-200 mb-4">
          {name}: daily credits ({usd(data.cost_usd)} over {days} days)
        </h3>
        <div className="h-56">
          <ResponsiveContainer width="100%" height="100%">
            <BarChart data={data.daily}>
              <XAxis
                dataKey="date"
                tickFormatter={(v: string) => format(parseISO(v), 'MMM d')}
                stroke="#6b7280"
                fontSize={11}
              />
              <YAxis stroke="#6b7280" fontSize={11} width={45} />
              <Tooltip
                contentStyle={{ background: '#111827', border: '1px solid #374151', borderRadius: 8 }}
                labelFormatter={(v) => format(parseISO(String(v)), 'EEE MMM d')}
                formatter={(v: number, key: string) => [
                  credits(v),
                  key === 'compute_credits' ? 'Compute credits' : 'Cloud services credits',
                ]}
              />
              <Bar dataKey="compute_credits" stackId="c" fill="#38bdf8" />
              <Bar dataKey="cloud_services_credits" stackId="c" fill="#a78bfa" />
            </BarChart>
          </ResponsiveContainer>
        </div>
      </div>
      <div className="bg-gray-800 rounded-xl border border-gray-700 p-5">
        <h3 className="text-sm font-semibold text-gray-200 mb-4">Compute by warehouse</h3>
        {data.by_warehouse.length === 0 ? (
          <p className="text-sm text-gray-500">No warehouse compute: cloud services only.</p>
        ) : (
          <ul className="space-y-3">
            {data.by_warehouse.map((w) => (
              <li key={w.warehouse_name}>
                <div className="flex justify-between text-sm">
                  <span className="text-gray-300">{w.warehouse_name}</span>
                  <span className="text-gray-400 tabular-nums">
                    {usd(w.cost_usd)} · {w.query_count.toLocaleString()} queries
                  </span>
                </div>
                <div className="mt-1 h-1.5 rounded-full bg-gray-700 overflow-hidden">
                  <div className="h-full bg-frost-400 rounded-full" style={{ width: `${w.pct_of_user}%` }} />
                </div>
              </li>
            ))}
          </ul>
        )}
      </div>
    </div>
  );
}

export default function Users() {
  const [days, setDays] = useState(30);
  const [selected, setSelected] = useState<string | null>(null);
  const [sort, setSort] = useState<{ key: SortKey; desc: boolean }>({ key: 'credits', desc: true });

  const { data, isLoading, isError, error, refetch } = useQuery({
    queryKey: ['userCosts', days],
    queryFn: () => getUserCosts(days),
  });

  const users = useMemo(() => {
    const rows = [...(data?.users ?? [])];
    const { key, desc } = sort;
    rows.sort((a, b) => {
      const av = a[key];
      const bv = b[key];
      if (av === bv) return 0;
      if (av === null) return 1; // n/a always last
      if (bv === null) return -1;
      const cmp = av < bv ? -1 : 1;
      return desc ? -cmp : cmp;
    });
    return rows;
  }, [data, sort]);

  const chartData = useMemo(
    () => (data?.daily ?? []).map((d) => ({ date: d.date, ...d.credits })),
    [data]
  );

  const overBudget = (data?.users ?? []).filter((u) => u.over_budget).length;
  const top = data?.users[0];

  const btnCls = (active: boolean) =>
    `px-3 py-1.5 rounded-lg text-sm font-medium transition-colors duration-150 ${
      active
        ? 'bg-frost-500/20 text-frost-400 border border-frost-500/30'
        : 'bg-gray-800 text-gray-400 border border-gray-700 hover:border-gray-600 hover:text-gray-200'
    }`;

  function sortBy(key: SortKey) {
    setSort((s) => ({ key, desc: s.key === key ? !s.desc : key !== 'user_name' }));
  }

  function Th({ k, label, right = true }: { k: SortKey; label: string; right?: boolean }) {
    return (
      <th className={clsx('px-4 py-3 font-medium', right ? 'text-right' : 'text-left')}>
        <button onClick={() => sortBy(k)} className="inline-flex items-center gap-1 hover:text-gray-200">
          {label}
          {sort.key === k && (sort.desc ? <ArrowDown size={12} /> : <ArrowUp size={12} />)}
        </button>
      </th>
    );
  }

  return (
    <div className="p-6 space-y-5">
      {/* Header */}
      <div className="flex items-center justify-between flex-wrap gap-4">
        <div>
          <h1 className="text-2xl font-bold text-white">Users</h1>
          <p className="text-sm text-gray-500 mt-0.5">Who is spending the credits</p>
        </div>
        <div className="flex items-center gap-3">
          <div className="flex items-center gap-1 bg-gray-900 rounded-lg p-1 border border-gray-800">
            {[7, 14, 30].map((d) => (
              <button key={d} onClick={() => setDays(d)} className={btnCls(days === d)}>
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
          <p className="text-lg font-medium text-gray-200">Failed to load user costs</p>
          <p className="text-sm text-gray-500">{(error as Error)?.message}</p>
        </div>
      )}

      {!isError && (
        <>
          {/* Metric cards */}
          <div className="grid grid-cols-1 sm:grid-cols-2 xl:grid-cols-4 gap-4">
            <MetricCard
              title="Spend by users"
              value={data ? usd(data.total_cost_usd) : ''}
              subtitle={data ? `${credits(data.total_credits)} credits in ${days} days` : undefined}
              icon={<DollarSign size={18} />}
              loading={isLoading}
            />
            <MetricCard
              title="Active users"
              value={data?.user_count ?? 0}
              subtitle={overBudget ? `${overBudget} over budget` : 'None over budget'}
              icon={<UsersIcon size={18} />}
              loading={isLoading}
            />
            <MetricCard
              title="Top spender"
              value={top && top.credits > 0 ? top.user_name : 'None'}
              subtitle={top && top.credits > 0 ? `${top.pct_of_total.toFixed(0)}% of user spend` : undefined}
              icon={<Zap size={18} />}
              loading={isLoading}
            />
            <MetricCard
              title="Idle warehouse time"
              value={data ? usd(data.idle_cost_usd) : ''}
              subtitle={
                data?.method === 'estimated'
                  ? 'Not separable when estimating'
                  : data
                    ? `${credits(data.idle_credits)} credits with no query running`
                    : undefined
              }
              icon={<Coffee size={18} />}
              loading={isLoading}
            />
          </div>

          {data && (
            <div className="flex items-start gap-2 px-4 py-3 rounded-lg border border-gray-800 bg-gray-900 text-xs text-gray-400">
              <Info size={14} className="mt-0.5 flex-shrink-0 text-frost-400" />
              <span>{METHOD_NOTE[data.method]}</span>
            </div>
          )}

          {/* Daily stacked chart */}
          {data && data.series_users.length > 0 && (
            <div className="bg-gray-800 rounded-xl border border-gray-700 p-5">
              <h2 className="text-sm font-semibold text-gray-200 mb-4">Daily credits by user</h2>
              <div className="h-72">
                <ResponsiveContainer width="100%" height="100%">
                  <BarChart data={chartData}>
                    <XAxis
                      dataKey="date"
                      tickFormatter={(v: string) => format(parseISO(v), 'MMM d')}
                      stroke="#6b7280"
                      fontSize={11}
                    />
                    <YAxis stroke="#6b7280" fontSize={11} width={45} />
                    <Tooltip
                      contentStyle={{ background: '#111827', border: '1px solid #374151', borderRadius: 8 }}
                      labelFormatter={(v) => format(parseISO(String(v)), 'EEE MMM d')}
                      formatter={(v: number, name: string) => [`${credits(v)} credits`, name]}
                    />
                    <Legend wrapperStyle={{ fontSize: 12 }} />
                    {data.series_users.map((name, i) => (
                      <Bar
                        key={name}
                        dataKey={name}
                        stackId="users"
                        fill={
                          i === data.series_users.length - 1 && name === 'Other'
                            ? OTHER_COLOR
                            : SERIES_COLORS[i % SERIES_COLORS.length]
                        }
                      />
                    ))}
                  </BarChart>
                </ResponsiveContainer>
              </div>
            </div>
          )}

          {/* Table */}
          {data && data.users.length > 0 && (
            <div className="bg-gray-800 rounded-xl border border-gray-700 overflow-x-auto">
              <table className="w-full text-sm">
                <thead className="text-xs text-gray-400 border-b border-gray-700">
                  <tr>
                    <Th k="user_name" label="User" right={false} />
                    <Th k="credits" label="Cost" />
                    <th className="px-4 py-3 font-medium text-right">Share</th>
                    <Th k="query_count" label="Queries" />
                    <Th k="execution_hours" label="Run time" />
                    <th className="px-4 py-3 font-medium text-left">Top warehouse</th>
                    {data.has_previous_period && <Th k="change_pct" label={`vs prior ${days}d`} />}
                    <th className="px-4 py-3 font-medium text-left">Budget</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-gray-700/60">
                  {users.map((u) => (
                    <tr
                      key={u.user_name}
                      onClick={() => setSelected(selected === u.user_name ? null : u.user_name)}
                      className={clsx(
                        'cursor-pointer transition-colors',
                        selected === u.user_name ? 'bg-frost-500/10' : 'hover:bg-gray-700/40'
                      )}
                    >
                      <td className="px-4 py-3 font-medium text-gray-200">{u.user_name}</td>
                      <td className="px-4 py-3 text-right tabular-nums text-gray-200">
                        {usd(u.cost_usd)}
                        <div className="text-xs text-gray-500">{credits(u.credits)} cr</div>
                      </td>
                      <td className="px-4 py-3 text-right tabular-nums text-gray-400">
                        {u.pct_of_total.toFixed(1)}%
                      </td>
                      <td className="px-4 py-3 text-right tabular-nums text-gray-400">
                        {u.query_count.toLocaleString()}
                      </td>
                      <td className="px-4 py-3 text-right tabular-nums text-gray-400">
                        {u.execution_hours.toFixed(1)}h
                      </td>
                      <td className="px-4 py-3 text-gray-400">{u.top_warehouse ?? 'None'}</td>
                      {data.has_previous_period && (
                        <td className="px-4 py-3 text-right">
                          <Change value={u.change_pct} />
                        </td>
                      )}
                      <td className="px-4 py-3">
                        <Budget user={u} />
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}

          {selected && <UserDetailPanel name={selected} days={days} />}

          {data && data.users.length === 0 && (
            <div className="text-center py-16 text-gray-500">
              <UsersIcon size={40} className="mx-auto mb-3 opacity-30" />
              <p className="text-sm">No user activity for this period. Run a sync to load it.</p>
            </div>
          )}
        </>
      )}
    </div>
  );
}
