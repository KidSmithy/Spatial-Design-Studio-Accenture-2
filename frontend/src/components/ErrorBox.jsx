import React from 'react';
import { AlertTriangle } from 'lucide-react';

export default function ErrorBox({ title, error }) {
  return (
    <div role="alert" className="bg-critical/10 border border-critical/40 rounded-xl p-4 text-sm">
      <div className="flex items-center gap-2 font-semibold text-critical">
        <AlertTriangle className="w-4 h-4" /> {title}
      </div>
      <p className="mt-1 text-critical font-mono text-xs break-words whitespace-pre-wrap">{error.message}</p>
      {error.status !== null && (
        <p className="mt-1 text-[11px] text-critical font-mono">HTTP {error.status}</p>
      )}
    </div>
  );
}
