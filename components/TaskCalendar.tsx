"use client";

import { useState, useRef, useCallback } from "react";
import { motion, AnimatePresence, useSpring, useMotionValue } from "framer-motion";
import { ChevronLeft, ChevronRight } from "lucide-react";

type Task = {
  id: string;
  projectName: string;
  workerName: string;
  status: string;
  deadline: string | null;
};

type RippleState = { taskId: string; x: number; y: number } | null;

interface Props {
  tasks: Task[];
  onDeadlineChange: (taskId: string, deadline: string, x: number, y: number) => Promise<void>;
  ripple: RippleState;
}

// ── Draggable task pill ───────────────────────────────────────────────────────

function DraggableTask({
  task,
  onDropOnDay,
  isRippling,
}: {
  task: Task;
  onDropOnDay: (taskId: string, mm: number, dd: number, x: number, y: number) => void;
  isRippling: boolean;
}) {
  const daysUntil = task.deadline
    ? Math.ceil((new Date(task.deadline).getTime() - Date.now()) / 86400000)
    : null;
  const isNear = daysUntil !== null && daysUntil <= 3 && daysUntil >= 0;

  const x = useMotionValue(0);
  const y = useMotionValue(0);
  const springX = useSpring(x, { stiffness: 500, damping: 30 });
  const springY = useSpring(y, { stiffness: 500, damping: 30 });

  function handleDragEnd(e: MouseEvent | TouchEvent | PointerEvent) {
    x.set(0);
    y.set(0);

    const clientX = "clientX" in e ? e.clientX : (e as TouchEvent).changedTouches[0].clientX;
    const clientY = "clientY" in e ? e.clientY : (e as TouchEvent).changedTouches[0].clientY;

    // Find the calendar cell under the drop point
    const el = document.elementFromPoint(clientX, clientY);
    const cell = el?.closest("[data-calendar-day]");
    if (cell) {
      const mm = Number((cell as HTMLElement).dataset.month);
      const dd = Number((cell as HTMLElement).dataset.day);
      onDropOnDay(task.id, mm, dd, clientX, clientY);
    }
  }

  return (
    <motion.div
      drag
      dragElastic={0.15}
      dragMomentum={false}
      style={{ x: springX, y: springY }}
      onDragEnd={handleDragEnd}
      whileDrag={{ scale: 1.08, zIndex: 50, boxShadow: "0 0 24px rgba(0,255,255,0.3)" }}
      whileHover={{ scale: 1.04 }}
      transition={{ type: "spring", stiffness: 400, damping: 22 }}
      className={`relative overflow-hidden cursor-grab active:cursor-grabbing text-[11px] font-medium px-2 py-1 rounded-lg leading-tight select-none ${
        isNear
          ? "bg-cyan-400/20 text-cyan-300 border border-cyan-400/40"
          : "bg-white/5 text-gray-300 border border-white/10"
      }`}
    >
      {/* Near-deadline pulse */}
      {isNear && (
        <motion.div
          className="absolute inset-0 rounded-lg bg-cyan-400/10"
          animate={{ opacity: [0, 0.6, 0] }}
          transition={{ duration: 1.6, repeat: Infinity, ease: "easeInOut" }}
        />
      )}
      {/* Ripple */}
      <AnimatePresence>
        {isRippling && (
          <motion.div
            key="ripple"
            className="absolute inset-0 rounded-lg"
            style={{ background: "radial-gradient(circle, rgba(0,255,255,0.5) 0%, transparent 70%)" }}
            initial={{ scale: 0, opacity: 1 }}
            animate={{ scale: 2.5, opacity: 0 }}
            exit={{ opacity: 0 }}
            transition={{ duration: 0.85, ease: "easeOut" }}
          />
        )}
      </AnimatePresence>
      <span className="relative z-10 truncate block max-w-[120px]">{task.projectName}</span>
    </motion.div>
  );
}

// ── Calendar grid ─────────────────────────────────────────────────────────────

export default function TaskCalendar({ tasks, onDeadlineChange, ripple }: Props) {
  const now = new Date();
  const [year, setYear] = useState(now.getFullYear());
  const [month, setMonth] = useState(now.getMonth()); // 0-indexed
  const [updating, setUpdating] = useState(false);

  const daysInMonth = new Date(year, month + 1, 0).getDate();
  const firstDow = new Date(year, month, 1).getDay(); // 0=Sun

  // Build weeks array
  const cells: (number | null)[] = [
    ...Array(firstDow).fill(null),
    ...Array.from({ length: daysInMonth }, (_, i) => i + 1),
  ];
  while (cells.length % 7 !== 0) cells.push(null);
  const weeks = Array.from({ length: cells.length / 7 }, (_, i) => cells.slice(i * 7, i * 7 + 7));

  // Index tasks by day
  const tasksByDay = new Map<number, Task[]>();
  tasks.forEach(t => {
    if (!t.deadline) return;
    const d = new Date(t.deadline);
    if (d.getFullYear() === year && d.getMonth() === month) {
      const day = d.getDate();
      if (!tasksByDay.has(day)) tasksByDay.set(day, []);
      tasksByDay.get(day)!.push(t);
    }
  });

  const handleDropOnDay = useCallback(
    async (taskId: string, mm: number, dd: number, px: number, py: number) => {
      if (updating) return;
      setUpdating(true);
      const deadline = `${String(mm).padStart(2, "0")}/${String(dd).padStart(2, "0")}`;
      await onDeadlineChange(taskId, deadline, px, py);
      setUpdating(false);
    },
    [onDeadlineChange, updating]
  );

  const prevMonth = () => {
    if (month === 0) { setYear(y => y - 1); setMonth(11); }
    else setMonth(m => m - 1);
  };
  const nextMonth = () => {
    if (month === 11) { setYear(y => y + 1); setMonth(0); }
    else setMonth(m => m + 1);
  };

  const DOW = ["日", "月", "火", "水", "木", "金", "土"];
  const todayDay = now.getFullYear() === year && now.getMonth() === month ? now.getDate() : -1;

  return (
    <div className="space-y-4">
      {/* Month nav */}
      <div className="flex items-center gap-4">
        <motion.button
          whileHover={{ scale: 1.1 }} whileTap={{ scale: 0.9 }}
          onClick={prevMonth}
          className="p-2 rounded-xl hover:bg-white/5 text-gray-400 hover:text-white transition-colors"
        >
          <ChevronLeft className="w-5 h-5" />
        </motion.button>
        <span className="text-lg font-bold tabular-nums min-w-[120px] text-center">
          {year}年 {month + 1}月
        </span>
        <motion.button
          whileHover={{ scale: 1.1 }} whileTap={{ scale: 0.9 }}
          onClick={nextMonth}
          className="p-2 rounded-xl hover:bg-white/5 text-gray-400 hover:text-white transition-colors"
        >
          <ChevronRight className="w-5 h-5" />
        </motion.button>
        {updating && (
          <span className="text-xs text-cyan-400 animate-pulse ml-auto">更新中...</span>
        )}
      </div>

      {/* Grid */}
      <div className="rounded-2xl overflow-hidden border border-white/5">
        {/* DOW header */}
        <div className="grid grid-cols-7 bg-white/[0.02]">
          {DOW.map((d, i) => (
            <div
              key={d}
              className={`py-2 text-center text-xs font-semibold ${
                i === 0 ? "text-rose-400" : i === 6 ? "text-cyan-400" : "text-gray-500"
              }`}
            >
              {d}
            </div>
          ))}
        </div>

        {/* Weeks */}
        {weeks.map((week, wi) => (
          <div key={wi} className="grid grid-cols-7 divide-x divide-white/5 border-t border-white/5">
            {week.map((day, di) => {
              const isToday = day === todayDay;
              const dayTasks = day ? (tasksByDay.get(day) ?? []) : [];

              return (
                <div
                  key={di}
                  data-calendar-day={day ?? undefined}
                  data-month={month + 1}
                  data-day={day ?? undefined}
                  className={`min-h-[100px] p-2 transition-colors ${
                    day
                      ? "hover:bg-white/[0.03] cursor-default"
                      : "bg-black/20 opacity-30"
                  } ${isToday ? "bg-cyan-400/5" : ""}`}
                >
                  {day && (
                    <>
                      <div className={`text-xs mb-2 font-mono w-6 h-6 flex items-center justify-center rounded-full ${
                        isToday
                          ? "bg-cyan-400 text-black font-bold"
                          : di === 0
                          ? "text-rose-400"
                          : di === 6
                          ? "text-cyan-400/70"
                          : "text-gray-500"
                      }`}>
                        {day}
                      </div>
                      <div className="space-y-1">
                        {dayTasks.map(task => (
                          <DraggableTask
                            key={task.id}
                            task={task}
                            onDropOnDay={handleDropOnDay}
                            isRippling={ripple?.taskId === task.id}
                          />
                        ))}
                      </div>
                    </>
                  )}
                </div>
              );
            })}
          </div>
        ))}
      </div>

      {/* Unscheduled tasks */}
      {tasks.filter(t => !t.deadline).length > 0 && (
        <div className="mt-6">
          <p className="text-xs text-gray-500 mb-3 font-semibold uppercase tracking-widest">期限未設定</p>
          <div className="flex flex-wrap gap-2">
            {tasks
              .filter(t => !t.deadline)
              .map(task => (
                <DraggableTask
                  key={task.id}
                  task={task}
                  onDropOnDay={handleDropOnDay}
                  isRippling={ripple?.taskId === task.id}
                />
              ))}
          </div>
          <p className="text-[11px] text-gray-600 mt-2">カレンダーの日付マスにドラッグして期限を設定。</p>
        </div>
      )}
    </div>
  );
}
