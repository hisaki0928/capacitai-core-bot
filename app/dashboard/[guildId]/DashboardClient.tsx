"use client";

import { useState } from "react";
import { motion, AnimatePresence } from "framer-motion";
import TaskCalendar from "@/components/TaskCalendar";
import { LayoutGrid, CalendarDays, Activity } from "lucide-react";

type Task = {
  id: string;
  guildId: string;
  projectName: string;
  workerName: string;
  status: string;
  deadline: string | null;
  driveUrl: string | null;
  threadId: string;
  assignType: string;
  createdAt: string;
  updatedAt: string;
};

type Guild = {
  id: string;
  guildId: string;
  name: string;
  createdAt: string;
  updatedAt: string;
};

type View = "board" | "calendar";

export default function DashboardClient({ guild, tasks: initialTasks }: { guild: Guild; tasks: Task[] }) {
  const [tasks, setTasks] = useState<Task[]>(initialTasks);
  const [view, setView] = useState<View>("board");
  const [ripple, setRipple] = useState<{ taskId: string; x: number; y: number } | null>(null);

  async function handleDeadlineChange(taskId: string, deadline: string, pointerX: number, pointerY: number) {
    const res = await fetch("/api/tasks/deadline", {
      method: "PATCH",
      headers: {
        "Content-Type": "application/json",
        "x-api-key": process.env.NEXT_PUBLIC_CORE_API_KEY ?? "",
      },
      body: JSON.stringify({
        ThreadID: tasks.find(t => t.id === taskId)?.threadId,
        Deadline: deadline,
        guildId: guild.guildId,
      }),
    });

    if (res.ok) {
      const { task } = await res.json();
      setTasks(prev => prev.map(t => t.id === taskId ? { ...t, deadline: task.deadline } : t));
      setRipple({ taskId, x: pointerX, y: pointerY });
      setTimeout(() => setRipple(null), 900);
    }
  }

  const total = tasks.length;
  const inProgress = tasks.filter(t => t.status === "進行中").length;
  const done = tasks.filter(t => t.status === "完了").length;
  const overdue = tasks.filter(t => t.deadline && new Date(t.deadline) < new Date() && t.status !== "完了").length;

  return (
    <div className="min-h-screen bg-[#0C0C0C] text-white font-sans antialiased">
      {/* Header */}
      <header className="border-b border-white/5 px-8 py-5 flex items-center justify-between">
        <div>
          <div className="text-xs font-mono text-cyan-400 tracking-widest uppercase mb-1">Core / {guild.guildId}</div>
          <h1 className="text-xl font-bold tracking-tight">{guild.name}</h1>
        </div>
        <div className="flex items-center gap-2">
          {(["board", "calendar"] as View[]).map(v => (
            <motion.button
              key={v}
              onClick={() => setView(v)}
              whileHover={{ scale: 1.04 }}
              whileTap={{ scale: 0.96 }}
              className={`flex items-center gap-2 px-4 py-2 rounded-xl text-sm font-medium transition-colors ${
                view === v
                  ? "bg-cyan-400/10 text-cyan-400 border border-cyan-400/30"
                  : "text-gray-400 hover:text-white"
              }`}
            >
              {v === "board" ? <LayoutGrid className="w-4 h-4" /> : <CalendarDays className="w-4 h-4" />}
              {v === "board" ? "ボード" : "カレンダー"}
            </motion.button>
          ))}
        </div>
      </header>

      {/* Stats */}
      <div className="px-8 py-6 grid grid-cols-4 gap-4">
        {[
          { label: "全案件", value: total, color: "text-white" },
          { label: "進行中", value: inProgress, color: "text-cyan-400" },
          { label: "完了", value: done, color: "text-emerald-400" },
          { label: "期限超過", value: overdue, color: "text-rose-400" },
        ].map(({ label, value, color }) => (
          <motion.div
            key={label}
            initial={{ opacity: 0, y: 12 }}
            animate={{ opacity: 1, y: 0 }}
            className="bg-white/[0.03] border border-white/5 rounded-2xl p-5 backdrop-blur-xl"
          >
            <div className="text-xs text-gray-500 mb-1 flex items-center gap-1.5">
              <Activity className="w-3 h-3" /> {label}
            </div>
            <div className={`text-3xl font-bold tabular-nums ${color}`}>{value}</div>
          </motion.div>
        ))}
      </div>

      {/* Main content */}
      <main className="px-8 pb-16">
        <AnimatePresence mode="wait">
          {view === "board" ? (
            <motion.div
              key="board"
              initial={{ opacity: 0, x: -12 }}
              animate={{ opacity: 1, x: 0 }}
              exit={{ opacity: 0, x: 12 }}
              className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 xl:grid-cols-4 gap-4"
            >
              {tasks.map(task => (
                <TaskBoardCard key={task.id} task={task} ripple={ripple} />
              ))}
              {tasks.length === 0 && (
                <div className="col-span-full text-center text-gray-600 py-24 text-sm">
                  案件がまだありません。Discordの✅リアクションで追加してください。
                </div>
              )}
            </motion.div>
          ) : (
            <motion.div
              key="calendar"
              initial={{ opacity: 0, x: 12 }}
              animate={{ opacity: 1, x: 0 }}
              exit={{ opacity: 0, x: -12 }}
            >
              <TaskCalendar tasks={tasks} onDeadlineChange={handleDeadlineChange} ripple={ripple} />
            </motion.div>
          )}
        </AnimatePresence>
      </main>
    </div>
  );
}

function TaskBoardCard({ task, ripple }: { task: Task; ripple: { taskId: string } | null }) {
  const isRippling = ripple?.taskId === task.id;
  const daysUntilDeadline = task.deadline
    ? Math.ceil((new Date(task.deadline).getTime() - Date.now()) / 86400000)
    : null;
  const isNear = daysUntilDeadline !== null && daysUntilDeadline <= 3 && daysUntilDeadline >= 0;
  const isOverdue = daysUntilDeadline !== null && daysUntilDeadline < 0 && task.status !== "完了";

  return (
    <motion.div
      layout
      initial={{ opacity: 0, scale: 0.96 }}
      animate={{ opacity: 1, scale: 1 }}
      whileHover={{ y: -4, scale: 1.02 }}
      transition={{ type: "spring", stiffness: 300, damping: 20 }}
      className={`relative overflow-hidden bg-white/[0.03] border rounded-2xl p-5 backdrop-blur-xl cursor-default ${
        isNear ? "border-cyan-400/40" : "border-white/5"
      }`}
    >
      {/* Near-deadline pulse ring */}
      {isNear && (
        <motion.div
          className="absolute inset-0 rounded-2xl border border-cyan-400/30"
          animate={{ opacity: [0.3, 0.8, 0.3], scale: [1, 1.02, 1] }}
          transition={{ duration: 2, repeat: Infinity, ease: "easeInOut" }}
        />
      )}

      {/* Ripple effect on successful deadline update */}
      <AnimatePresence>
        {isRippling && (
          <motion.div
            key="ripple"
            className="absolute inset-0 rounded-2xl bg-cyan-400/10 pointer-events-none"
            initial={{ scale: 0.8, opacity: 0.8 }}
            animate={{ scale: 1.4, opacity: 0 }}
            exit={{ opacity: 0 }}
            transition={{ duration: 0.8, ease: "easeOut" }}
          />
        )}
      </AnimatePresence>

      <div className="relative z-10 space-y-3">
        <div className="flex items-start justify-between gap-2">
          <h3 className="font-semibold text-sm leading-snug line-clamp-2">{task.projectName}</h3>
          <StatusBadge status={task.status} />
        </div>

        <div className="text-xs text-gray-400">{task.workerName}</div>

        <div className="flex items-center justify-between text-xs">
          {task.deadline ? (
            <span className={`font-mono tabular-nums ${
              isOverdue ? "text-rose-400" : isNear ? "text-cyan-400" : "text-gray-400"
            }`}>
              {formatDeadline(task.deadline)}
              {daysUntilDeadline !== null && (
                <span className="ml-1 opacity-70">
                  ({isOverdue ? `${Math.abs(daysUntilDeadline)}日超過` : `${daysUntilDeadline}日`})
                </span>
              )}
            </span>
          ) : (
            <span className="text-gray-600 italic">期限未設定</span>
          )}

          {task.driveUrl && (
            <a
              href={task.driveUrl}
              target="_blank"
              rel="noreferrer"
              className="text-cyan-400/60 hover:text-cyan-400 transition-colors"
              onClick={e => e.stopPropagation()}
            >
              Drive ↗
            </a>
          )}
        </div>
      </div>
    </motion.div>
  );
}

function StatusBadge({ status }: { status: string }) {
  const map: Record<string, string> = {
    "進行中": "bg-cyan-400/10 text-cyan-300 border-cyan-400/20",
    "完了":   "bg-emerald-400/10 text-emerald-300 border-emerald-400/20",
    "保留":   "bg-amber-400/10 text-amber-300 border-amber-400/20",
  };
  return (
    <span className={`shrink-0 text-[10px] font-medium px-2 py-0.5 rounded-full border ${map[status] ?? "bg-white/5 text-gray-400 border-white/10"}`}>
      {status}
    </span>
  );
}

function formatDeadline(iso: string) {
  const d = new Date(iso);
  return `${d.getMonth() + 1}/${d.getDate()}`;
}
