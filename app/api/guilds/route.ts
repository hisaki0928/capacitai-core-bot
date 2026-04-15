import { NextRequest, NextResponse } from "next/server";
import { prisma } from "@/lib/prisma";
import { validateApiKey } from "@/lib/auth";

// GET /api/guilds?guildId=xxx — Bot がギルド設定を取得
export async function GET(req: NextRequest) {
  const authErr = validateApiKey(req);
  if (authErr) return authErr;

  const guildId = req.nextUrl.searchParams.get("guildId");
  if (!guildId) {
    return NextResponse.json({ error: "guildId is required" }, { status: 400 });
  }

  const guild = await prisma.guild.findUnique({ where: { guildId } });
  if (!guild) {
    return NextResponse.json({ error: "Guild not found" }, { status: 404 });
  }

  return NextResponse.json({ guild });
}

// POST /api/guilds — ギルド設定を登録 / 更新
export async function POST(req: NextRequest) {
  const authErr = validateApiKey(req);
  if (authErr) return authErr;

  const body = await req.json();
  const {
    guildId, name,
    boardChannelId, progressChannelId,
    driveFolderId, customMessage,
  } = body;

  if (!guildId) {
    return NextResponse.json({ error: "guildId is required" }, { status: 422 });
  }

  const guild = await prisma.guild.upsert({
    where: { guildId },
    create: {
      guildId,
      name: name || `Guild ${guildId}`,
      boardChannelId: boardChannelId || null,
      progressChannelId: progressChannelId || null,
      driveFolderId: driveFolderId || null,
      customMessage: customMessage || null,
    },
    update: {
      name: name || undefined,
      boardChannelId: boardChannelId ?? undefined,
      progressChannelId: progressChannelId ?? undefined,
      driveFolderId: driveFolderId ?? undefined,
      customMessage: customMessage ?? undefined,
    },
  });

  return NextResponse.json({ success: true, guild });
}
