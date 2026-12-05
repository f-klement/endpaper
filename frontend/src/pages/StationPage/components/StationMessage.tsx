import type { ReactNode } from "react";

interface StationMessageProps {
  message: string;
  action?: ReactNode;
}

/** One sentence in the middle of the screen, and what to do about it. */
export default function StationMessage({
  message,
  action,
}: StationMessageProps) {
  return (
    <main className="mx-auto flex min-h-screen max-w-md flex-col items-center justify-center gap-4 px-4 text-center">
      <p className="text-base text-paper-900 dark:text-paper-100">{message}</p>
      {action}
    </main>
  );
}
