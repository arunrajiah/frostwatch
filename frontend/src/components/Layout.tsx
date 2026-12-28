import { useEffect, useState } from 'react';
import { NavLink } from 'react-router-dom';
import {
  LayoutDashboard,
  Database,
  BarChart2,
  AlertTriangle,
  FileText,
  Settings,
  Wind,
  RefreshCw,
  Clock,
  ChevronRight,
  Package,
  PiggyBank,
  Layers,
  Users,
  LogOut,
  Building2,
  Eye,
} from 'lucide-react';
import { useQuery, useMutation, useQueryClient } from '@tanstack/react-query';
import {
  triggerSync,
  getSyncStatus,
  getAccounts,
  getSelectedAccount,
  setSelectedAccount,
  getAuthStatus,
  signOut,
} from '../api/client';
import { AUTH_QUERY_KEY, READ_ONLY_TITLE } from './AuthGate';
import { formatDistanceToNow } from 'date-fns';
import clsx from 'clsx';

const navItems = [
  { to: '/', icon: LayoutDashboard, label: 'Dashboard' },
  { to: '/savings', icon: PiggyBank, label: 'Savings' },
  { to: '/queries', icon: Database, label: 'Queries' },
  { to: '/warehouses', icon: BarChart2, label: 'Warehouses' },
  { to: '/users', icon: Users, label: 'Users' },
  { to: '/teams', icon: Building2, label: 'Teams' },
  { to: '/dbt', icon: Package, label: 'dbt Models' },
  { to: '/anomalies', icon: AlertTriangle, label: 'Anomalies' },
  { to: '/reports', icon: FileText, label: 'Reports' },
  { to: '/settings', icon: Settings, label: 'Settings' },
];

interface LayoutProps {
  children: React.ReactNode;
}

export default function Layout({ children }: LayoutProps) {
  const [syncMessage, setSyncMessage] = useState<string | null>(null);
  const [account, setAccount] = useState<string | null>(getSelectedAccount());
  const queryClient = useQueryClient();

  const { data: accountsData } = useQuery({
    queryKey: ['accounts'],
    queryFn: getAccounts,
    refetchInterval: 60_000,
  });
  const accounts = accountsData?.accounts ?? [];
  const multiAccount = accounts.length > 1;

  function switchAccount(name: string | null) {
    setSelectedAccount(name);
    setAccount(name);
    // Every cached page belongs to the old account: drop it all and refetch.
    queryClient.removeQueries({ predicate: (q) => q.queryKey[0] !== 'accounts' });
    queryClient.invalidateQueries();
  }

  // Forget an account that was removed from config.yaml since it was picked.
  useEffect(() => {
    if (account && accountsData && !accounts.some((a) => a.name === account)) {
      switchAccount(null);
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [accountsData, account]);

  const activeAccount = account ?? accountsData?.default_account ?? null;
  const visibleNav = multiAccount
    ? [{ to: '/accounts', icon: Layers, label: 'All accounts' }, ...navItems]
    : navItems;

  const { data: syncStatus } = useQuery({
    queryKey: ['syncStatus'],
    queryFn: getSyncStatus,
    refetchInterval: 30_000,
  });

  const syncMutation = useMutation({
    mutationFn: triggerSync,
    onSuccess: () => {
      setSyncMessage('Sync triggered successfully');
      setTimeout(() => setSyncMessage(null), 4000);
      queryClient.invalidateQueries({ queryKey: ['dashboard'] });
      queryClient.invalidateQueries({ queryKey: ['syncStatus'] });
    },
    onError: (err: Error) => {
      setSyncMessage(`Sync failed: ${err.message}`);
      setTimeout(() => setSyncMessage(null), 5000);
    },
  });

  const { data: auth } = useQuery({
    queryKey: AUTH_QUERY_KEY,
    queryFn: getAuthStatus,
    staleTime: Infinity,
  });

  async function handleSignOut() {
    const status = await signOut().catch(() => null);
    // Show the sign-in screen at once, then drop everything cached while signed in.
    queryClient.setQueryData(AUTH_QUERY_KEY, status ?? { auth_required: true, authenticated: false, read_only: auth?.read_only ?? false });
    queryClient.removeQueries({ predicate: (q) => q.queryKey[0] !== AUTH_QUERY_KEY[0] });
  }

  const lastSynced = syncStatus?.last_run_at
    ? formatDistanceToNow(new Date(syncStatus.last_run_at), { addSuffix: true })
    : null;

  return (
    <div className="flex h-screen overflow-hidden bg-gray-950">
      {/* Sidebar */}
      <aside className="flex flex-col w-64 min-h-screen bg-gray-950 border-r border-gray-800 flex-shrink-0">
        {/* Logo */}
        <div className="flex items-center gap-3 px-6 py-5 border-b border-gray-800">
          <div className="flex items-center justify-center w-9 h-9 rounded-lg bg-frost-500/20 text-frost-400">
            <Wind size={20} />
          </div>
          <div>
            <span className="text-lg font-bold text-white tracking-tight">FrostWatch</span>
            <p className="text-xs text-gray-500 leading-none mt-0.5">Snowflake Observability</p>
          </div>
        </div>

        {/* Account switcher */}
        {multiAccount && (
          <div className="px-3 pt-4">
            <label
              htmlFor="account-switcher"
              className="block px-1 pb-1.5 text-xs font-medium uppercase tracking-wider text-gray-500"
            >
              Snowflake account
            </label>
            <select
              id="account-switcher"
              value={activeAccount ?? ''}
              onChange={(e) => switchAccount(e.target.value)}
              className="w-full rounded-lg border border-gray-700 bg-gray-900 px-3 py-2 text-sm text-gray-100 focus:border-frost-500 focus:outline-none"
            >
              {accounts.map((a) => (
                <option key={a.name} value={a.name}>
                  {a.label}
                </option>
              ))}
            </select>
          </div>
        )}

        {/* Navigation */}
        <nav className="flex-1 px-3 py-4 space-y-1 overflow-y-auto">
          {visibleNav.map(({ to, icon: Icon, label }) => (
            <NavLink
              key={to}
              to={to}
              end={to === '/'}
              className={({ isActive }) =>
                clsx(
                  'flex items-center gap-3 px-3 py-2.5 rounded-lg text-sm font-medium transition-colors duration-150 group',
                  isActive
                    ? 'bg-frost-500/15 text-frost-400'
                    : 'text-gray-400 hover:bg-gray-800 hover:text-gray-100'
                )
              }
            >
              {({ isActive }) => (
                <>
                  <Icon
                    size={18}
                    className={clsx(
                      'flex-shrink-0 transition-colors duration-150',
                      isActive ? 'text-frost-400' : 'text-gray-500 group-hover:text-gray-300'
                    )}
                  />
                  <span>{label}</span>
                  {isActive && (
                    <ChevronRight size={14} className="ml-auto text-frost-400/60" />
                  )}
                </>
              )}
            </NavLink>
          ))}
        </nav>

        {/* Sync Section */}
        <div className="px-3 py-4 border-t border-gray-800 space-y-3">
          {syncMessage && (
            <div
              className={clsx(
                'px-3 py-2 rounded-lg text-xs',
                syncMessage.startsWith('Sync failed')
                  ? 'bg-red-500/10 text-red-400 border border-red-500/20'
                  : 'bg-green-500/10 text-green-400 border border-green-500/20'
              )}
            >
              {syncMessage}
            </div>
          )}

          {lastSynced && (
            <div className="flex items-center gap-2 px-3 text-xs text-gray-500">
              <Clock size={12} />
              <span>Synced {lastSynced}</span>
            </div>
          )}

          {auth?.read_only && (
            <div
              title={READ_ONLY_TITLE}
              className="flex items-center justify-center gap-1.5 px-3 py-1 rounded-md bg-gray-900 border border-gray-800 text-xs text-gray-400"
            >
              <Eye size={12} /> Read-only
            </div>
          )}

          <button
            onClick={() => syncMutation.mutate()}
            disabled={syncMutation.isPending || auth?.read_only}
            title={auth?.read_only ? READ_ONLY_TITLE : undefined}
            className="w-full flex items-center justify-center gap-2 px-4 py-2.5 rounded-lg bg-frost-500/10 text-frost-400 border border-frost-500/20 text-sm font-medium hover:bg-frost-500/20 transition-colors duration-150 disabled:opacity-60 disabled:cursor-not-allowed"
          >
            <RefreshCw
              size={15}
              className={clsx(syncMutation.isPending && 'animate-spin')}
            />
            {syncMutation.isPending ? 'Syncing…' : 'Sync Now'}
          </button>

          {auth?.auth_required && (
            <button
              onClick={handleSignOut}
              className="w-full flex items-center justify-center gap-2 px-4 py-1.5 rounded-lg text-xs text-gray-500 hover:text-gray-300 hover:bg-gray-900 transition-colors"
            >
              <LogOut size={13} /> Sign out
            </button>
          )}
        </div>
      </aside>

      {/* Main content */}
      <main className="flex-1 overflow-y-auto bg-gray-900">
        {children}
      </main>
    </div>
  );
}
