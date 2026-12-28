import { useEffect, useState } from "react";
import type { FormEvent, ReactNode } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Eye, KeyRound, Wind } from "lucide-react";
import { getAuthStatus, signIn, UNAUTHORIZED_EVENT } from "../api/client";

export const AUTH_QUERY_KEY = ["authStatus"];

/** True when the server runs in read-only viewer mode: hide or disable every change. */
export function useReadOnly(): boolean {
  const { data } = useQuery({
    queryKey: AUTH_QUERY_KEY,
    queryFn: getAuthStatus,
    staleTime: Infinity,
  });
  return data?.read_only ?? false;
}

export const READ_ONLY_TITLE = "Read-only mode: changes are turned off on this install";

/** A one-line notice for pages whose controls are disabled in read-only mode. */
export function ReadOnlyNotice({ what }: { what: string }) {
  if (!useReadOnly()) return null;
  return (
    <div className="flex items-center gap-2 px-4 py-2.5 rounded-lg bg-gray-800/60 border border-gray-700 text-sm text-gray-300">
      <Eye size={15} className="text-frost-400 shrink-0" />
      <span>
        Read-only mode: {what} Ask whoever runs FrostWatch to change{" "}
        <code>config.yaml</code>.
      </span>
    </div>
  );
}

function SignIn() {
  const queryClient = useQueryClient();
  const [token, setToken] = useState("");
  const mutation = useMutation({
    mutationFn: () => signIn(token),
    onSuccess: () => {
      setToken("");
      queryClient.invalidateQueries();
    },
  });

  function submit(e: FormEvent) {
    e.preventDefault();
    if (token.trim()) mutation.mutate();
  }

  return (
    <div className="min-h-screen flex items-center justify-center bg-gray-950 p-6">
      <form
        onSubmit={submit}
        className="w-full max-w-sm bg-gray-900 border border-gray-800 rounded-xl p-6 space-y-5"
      >
        <div className="flex items-center gap-3">
          <div className="flex items-center justify-center w-9 h-9 rounded-lg bg-frost-500/20 text-frost-400">
            <Wind size={20} />
          </div>
          <div>
            <h1 className="text-lg font-bold text-white">FrostWatch</h1>
            <p className="text-xs text-gray-500">Sign in to continue</p>
          </div>
        </div>
        <div className="space-y-1.5">
          <label htmlFor="token" className="block text-sm text-gray-300">
            Access token
          </label>
          <input
            id="token"
            type="password"
            autoComplete="current-password"
            autoFocus
            value={token}
            onChange={(e) => setToken(e.target.value)}
            className="w-full px-3 py-2 rounded-lg bg-gray-950 border border-gray-700 text-gray-100 text-sm focus:outline-none focus:border-frost-500"
          />
          <p className="text-xs text-gray-500">
            The <code>auth_token</code> from this install's config. Ask whoever
            runs FrostWatch for it.
          </p>
        </div>
        {mutation.isError && (
          <p className="text-sm text-red-400">
            {(mutation.error as Error).message}
          </p>
        )}
        <button
          type="submit"
          disabled={mutation.isPending || !token.trim()}
          className="w-full flex items-center justify-center gap-2 px-4 py-2.5 rounded-lg bg-frost-500/20 text-frost-400 border border-frost-500/30 text-sm font-medium hover:bg-frost-500/30 transition-colors disabled:opacity-60 disabled:cursor-not-allowed"
        >
          <KeyRound size={15} />
          {mutation.isPending ? "Signing in…" : "Sign in"}
        </button>
      </form>
    </div>
  );
}

/** Shows the sign-in screen when the server has an access token and we lack a session. */
export default function AuthGate({ children }: { children: ReactNode }) {
  const queryClient = useQueryClient();
  const { data, isLoading } = useQuery({
    queryKey: AUTH_QUERY_KEY,
    queryFn: getAuthStatus,
    staleTime: Infinity,
    retry: 1,
  });

  useEffect(() => {
    const onUnauthorized = () =>
      queryClient.invalidateQueries({ queryKey: AUTH_QUERY_KEY });
    window.addEventListener(UNAUTHORIZED_EVENT, onUnauthorized);
    return () => window.removeEventListener(UNAUTHORIZED_EVENT, onUnauthorized);
  }, [queryClient]);

  if (isLoading) return <div className="min-h-screen bg-gray-950" />;
  if (data && data.auth_required && !data.authenticated) return <SignIn />;
  return <>{children}</>;
}
