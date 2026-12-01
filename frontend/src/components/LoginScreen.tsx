import { useState, type FormEvent } from "react";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { api } from "../lib/api";
import { AUTH_QUERY_KEY } from "../lib/queryClient";
import { ErrorNote } from "./ui";

export default function LoginScreen() {
  const queryClient = useQueryClient();
  const [username, setUsername] = useState("");
  const [password, setPassword] = useState("");
  const loginMutation = useMutation({
    mutationFn: () => api.login(username.trim(), password),
    onSuccess: (signedIn) => queryClient.setQueryData(AUTH_QUERY_KEY, signedIn),
  });
  const submit = (event: FormEvent) => {
    event.preventDefault();
    loginMutation.mutate();
  };

  return (
    <div className="login-page">
      <div className="login-intro">
        <div className="brand"><BrandMark /><span>SentinelML</span></div>
        <p className="eyebrow">MODEL OBSERVABILITY</p>
        <h1>Confidence in every prediction.</h1>
        <p>Monitor your models, spot changes early, and make informed decisions from one workspace.</p>
      </div>
      <form className="login-card" onSubmit={submit} aria-label="Sign in">
        <p className="eyebrow">WELCOME BACK</p>
        <h2>Sign in to your workspace</h2>
        <p className="subtitle">Enter your credentials to continue.</p>
        <label className="field">
          <span className="field-head">Username</span>
          <input className="input" autoComplete="username" value={username} onChange={(event) => setUsername(event.target.value)} required autoFocus />
        </label>
        <label className="field">
          <span className="field-head">Password</span>
          <input
            className="input"
            type="password"
            autoComplete="current-password"
            value={password}
            onChange={(event) => setPassword(event.target.value)}
            required
          />
        </label>
        <ErrorNote error={loginMutation.error?.message} />
        <button className="btn btn-start" type="submit" disabled={loginMutation.isPending}>
          {loginMutation.isPending ? "Signing in…" : "Sign in"}
        </button>
      </form>
    </div>
  );
}

export function BrandMark() {
  return (
    <svg width="22" height="22" viewBox="0 0 32 32" aria-hidden="true">
      <path d="M16 3l11 5v8c0 6.2-4.5 11-11 13-6.5-2-11-6.8-11-13V8z" fill="none" stroke="#38bdf8" strokeWidth="2.2" />
      <path d="M10 16l4 4 8-8" fill="none" stroke="#38bdf8" strokeWidth="2.2" strokeLinecap="round" />
    </svg>
  );
}
