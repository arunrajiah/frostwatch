import { useQuery, useMutation, useQueryClient } from '@tanstack/react-query';
import { READ_ONLY_TITLE, useReadOnly } from '../components/AuthGate';
import { formatDistanceToNow } from 'date-fns';
import { AlertTriangle, DollarSign, Layers, PiggyBank, RefreshCw, Zap } from 'lucide-react';
import clsx from 'clsx';
import { getAccounts, setSelectedAccount, syncAllAccounts } from '../api/client';
import type { AccountSummary } from '../api/client';
import MetricCard from '../components/MetricCard';

function formatUSD(n: number) {
  return new Intl.NumberFormat('en-US', {
    style: 'currency',
    currency: 'USD',
    maximumFractionDigits: 0,
  }).format(n);
}

function lastSync(a: AccountSummary) {
  if (!a.last_synced) return 'Never synced';
  try {
    return formatDistanceToNow(new Date(a.last_synced), { addSuffix: true });
  } catch {
    return a.last_synced;
  }
}

export default function Accounts() {
  const readOnly = useReadOnly();
  const queryClient = useQueryClient();
  const { data, isLoading, error } = useQuery({ queryKey: ['accounts'], queryFn: getAccounts });

  const syncAll = useMutation({
    mutationFn: syncAllAccounts,
    onSuccess: () => {
      setTimeout(() => queryClient.invalidateQueries({ queryKey: ['accounts'] }), 5000);
    },
  });

  function open(name: string) {
    setSelectedAccount(name);
    // A fresh load puts the sidebar, the cache and every page on the new account.
    window.location.assign('/');
  }

  const maxCost = Math.max(1, ...(data?.accounts ?? []).map((a) => a.total_cost_30d));

  return (
    <div className="p-8 space-y-6">
      <div className="flex items-start justify-between gap-4">
        <div>
          <h1 className="text-2xl font-bold text-white flex items-center gap-2">
            <Layers size={22} className="text-frost-400" /> All accounts
          </h1>
          <p className="text-sm text-gray-400 mt-1">
            Every Snowflake account this install watches, side by side. Pick one to open its
            dashboard.
          </p>
        </div>
        <button
          onClick={() => syncAll.mutate()}
          disabled={syncAll.isPending || readOnly}
          title={readOnly ? READ_ONLY_TITLE : undefined}
          className="flex items-center gap-2 px-4 py-2 rounded-lg bg-frost-500/10 text-frost-400 border border-frost-500/20 text-sm font-medium hover:bg-frost-500/20 disabled:opacity-60"
        >
          <RefreshCw size={15} className={clsx(syncAll.isPending && 'animate-spin')} />
          Sync all accounts
        </button>
      </div>

      {syncAll.isError && (
        <div className="px-4 py-3 rounded-lg bg-red-500/10 text-red-400 border border-red-500/20 text-sm">
          {(syncAll.error as Error).message}
        </div>
      )}
      {syncAll.isSuccess && (
        <div className="px-4 py-3 rounded-lg bg-green-500/10 text-green-400 border border-green-500/20 text-sm">
          Syncing {syncAll.data.accounts.length} accounts one after another.
        </div>
      )}
      {error && (
        <div className="px-4 py-3 rounded-lg bg-red-500/10 text-red-400 border border-red-500/20 text-sm">
          {(error as Error).message}
        </div>
      )}

      <div className="grid grid-cols-1 md:grid-cols-2 xl:grid-cols-4 gap-4">
        <MetricCard
          title="Cost, last 7 days"
          value={data ? formatUSD(data.total_cost_7d) : '...'}
          icon={<DollarSign size={18} />}
          loading={isLoading}
        />
        <MetricCard
          title="Cost, last 30 days"
          value={data ? formatUSD(data.total_cost_30d) : '...'}
          icon={<Zap size={18} />}
          loading={isLoading}
        />
        <MetricCard
          title="Open anomalies"
          value={data ? String(data.open_anomalies) : '...'}
          icon={<AlertTriangle size={18} />}
          loading={isLoading}
        />
        <MetricCard
          title="Savings found per month"
          value={data ? formatUSD(data.monthly_savings_usd) : '...'}
          icon={<PiggyBank size={18} />}
          loading={isLoading}
        />
      </div>

      <div className="rounded-xl border border-gray-700 bg-gray-800 overflow-hidden">
        <table className="w-full text-sm">
          <thead className="bg-gray-900/60 text-xs uppercase tracking-wider text-gray-500">
            <tr>
              <th className="px-4 py-3 text-left">Account</th>
              <th className="px-4 py-3 text-left">30-day cost</th>
              <th className="px-4 py-3 text-right">7-day cost</th>
              <th className="px-4 py-3 text-right">Open anomalies</th>
              <th className="px-4 py-3 text-right">Savings / month</th>
              <th className="px-4 py-3 text-left">Last sync</th>
            </tr>
          </thead>
          <tbody className="divide-y divide-gray-700">
            {(data?.accounts ?? []).map((a) => (
              <tr
                key={a.name}
                onClick={() => open(a.name)}
                className="cursor-pointer hover:bg-gray-700/40"
              >
                <td className="px-4 py-3">
                  <div className="font-medium text-gray-100">{a.label}</div>
                  <div className="text-xs text-gray-500">
                    {a.snowflake_account || 'No Snowflake connection set'}
                  </div>
                  {a.error && <div className="text-xs text-red-400 mt-0.5">{a.error}</div>}
                </td>
                <td className="px-4 py-3 w-1/4">
                  <div className="flex items-center gap-2">
                    <div className="h-2 flex-1 rounded bg-gray-700">
                      <div
                        className="h-2 rounded bg-frost-500"
                        style={{ width: `${(a.total_cost_30d / maxCost) * 100}%` }}
                      />
                    </div>
                    <span className="w-16 text-right text-gray-200">
                      {formatUSD(a.total_cost_30d)}
                    </span>
                  </div>
                </td>
                <td className="px-4 py-3 text-right text-gray-300">{formatUSD(a.total_cost_7d)}</td>
                <td
                  className={clsx(
                    'px-4 py-3 text-right',
                    a.open_anomalies ? 'text-amber-400' : 'text-gray-400'
                  )}
                >
                  {a.open_anomalies}
                </td>
                <td className="px-4 py-3 text-right text-green-400">
                  {a.monthly_savings_usd == null ? (
                    <span className="text-gray-500">No audit yet</span>
                  ) : (
                    formatUSD(a.monthly_savings_usd)
                  )}
                </td>
                <td className="px-4 py-3 text-gray-400">
                  <span
                    className={clsx(a.last_sync_status === 'error' && 'text-red-400')}
                  >
                    {lastSync(a)}
                    {a.last_sync_status === 'error' && ' (failed)'}
                  </span>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  );
}
