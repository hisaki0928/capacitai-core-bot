import { NextRequest, NextResponse } from "next/server";
import { prisma } from "@/lib/prisma";
import { validateApiKey } from "@/lib/auth";

// PATCH /api/tasks/deadline — Bot からスレッド内日付を受信して納期更新
export async function PATCH(req: NextRequest) {
  const authErr = validateApiKey(req);
  if (authErr) return authErr;

  let body: { ThreadID?: string; Deadline?: string; guildId?: string };
  try {
    body = await req.json();
  } catch {
    return NextResponse.json({ error: "Invalid JSON" }, { status: 400 });
  }

  const { ThreadID, Deadline, guildId } = body;

  if (!ThreadID || !Deadline) {
    return NextResponse.json(
      { error: "ThreadID and Deadline are required" },
      { status: 422 }
    );
  }

  // "MM/DD" → Date（当年 or 翌年）
  const parsed = parseDeadline(Deadline);
  if (!parsed) {
    return NextResponse.json(
      { error: `Invalid deadline format: "${Deadline}". Expected MM/DD.` },
      { status: 422 }
    );
  }

  const task = await prisma.task.findUnique({ where: { threadId: ThreadID } });
  if (!task) {
    return NextResponse.json(
      { error: `Task with ThreadID "${ThreadID}" not found.` },
      { status: 404 }
    );
  }

  // guildId 一致チェック（マルチテナント分離）
  if (guildId && task.guildId !== guildId) {
    return NextResponse.json({ error: "Forbidden" }, { status: 403 });
  }

  const updated = await prisma.task.update({
    where: { threadId: ThreadID },
    data: { deadline: parsed },
  });

  return NextResponse.json({ success: true, task: updated });
}

/**
 * "MM/DD" → Date
 * 今日以降の最も近い同月日を返す。過去なら翌年にシフト。
 */
function parseDeadline(raw: string): Date | null {
  const m = raw.match(/^(\d{1,2})\/(\d{1,2})$/);
  if (!m) return null;

  const [, mo, da] = m.map(Number);
  const now = new Date();
  const year = now.getFullYear();

  let candidate = new Date(year, mo - 1, da, 0, 0, 0, 0);
  // 今日より過去なら翌年
  if (candidate <= now) {
    candidate = new Date(year + 1, mo - 1, da, 0, 0, 0, 0);
  }
  // 有効な日付かチェック
  if (
    candidate.getMonth() !== mo - 1 ||
    candidate.getDate() !== da
  ) {
    return null;
  }

  return candidate;
}
