import { NextRequest, NextResponse } from "next/server";
import { prisma } from "@/lib/prisma";
import { validateApiKey } from "@/lib/auth";

// POST /api/tasks — Bot から案件を登録
export async function POST(req: NextRequest) {
  const authErr = validateApiKey(req);
  if (authErr) return authErr;

  let body: Record<string, string>;
  try {
    body = await req.json();
  } catch {
    return NextResponse.json({ error: "Invalid JSON" }, { status: 400 });
  }

  const {
    guildId,
    ProjectName,
    WorkerName,
    ThreadID,
    DriveURL,
    Status,
    assignType,
  } = body;

  if (!guildId || !ProjectName || !WorkerName || !ThreadID) {
    return NextResponse.json(
      { error: "guildId, ProjectName, WorkerName, ThreadID are required" },
      { status: 422 }
    );
  }

  // ギルドが存在しない場合は自動作成（初回登録時）
  await prisma.guild.upsert({
    where: { guildId },
    create: { guildId, name: `Guild ${guildId}` },
    update: {},
  });

  const task = await prisma.task.upsert({
    where: { threadId: ThreadID },
    create: {
      guildId,
      projectName: ProjectName,
      workerName: WorkerName,
      threadId: ThreadID,
      driveUrl: DriveURL || null,
      status: Status || "進行中",
      assignType: assignType || "reaction",
    },
    update: {
      driveUrl: DriveURL || undefined,
      status: Status || undefined,
    },
  });

  return NextResponse.json({ success: true, task }, { status: 201 });
}

// GET /api/tasks?guildId=xxx — ダッシュボード用全タスク取得
export async function GET(req: NextRequest) {
  const authErr = validateApiKey(req);
  if (authErr) return authErr;

  const guildId = req.nextUrl.searchParams.get("guildId");
  if (!guildId) {
    return NextResponse.json({ error: "guildId is required" }, { status: 400 });
  }

  const tasks = await prisma.task.findMany({
    where: { guildId },
    orderBy: [{ deadline: "asc" }, { createdAt: "desc" }],
  });

  return NextResponse.json({ tasks });
}
