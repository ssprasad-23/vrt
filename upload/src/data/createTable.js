import fs from "fs";
import path from "path";
import { fileURLToPath } from "url";
import db from "../config/configDB.js";
import { log } from "../utility/logger.js";

const __filename = fileURLToPath(import.meta.url);
const __dirname = path.dirname(__filename);

export default async function initDb() {
  const tableExists = await db.query(`
    SELECT EXISTS (
      SELECT FROM information_schema.tables
      WHERE table_schema = 'public'
      AND table_name = 'videos'
    );
  `);

  if (!tableExists.rows[0].exists) {
    const sqlFile = path.join(__dirname, "../data/videosTable.sql");
    const createTableSQL = fs.readFileSync(sqlFile, "utf8");
    await db.query(createTableSQL);
    log("Videos table created");
  } else {
    log("Videos table already exists");
    await migrateEncodedKeys();
    await migrateModeration();
  }

  // video_reports references videos, so it's created after it. All IF NOT EXISTS, so it's safe
  // to run on every boot.
  await db.query(fs.readFileSync(path.join(__dirname, "videoReportsTable.sql"), "utf8"));
  log("Video reports table ready");
}

// Tables created before H.264 was added have a single transcoded_s3_key column (always AV1).
// Renames it to av1_s3_key and adds h264_s3_key. Safe to run on every boot.
async function migrateEncodedKeys() {
  const oldColumn = await db.query(`
    SELECT EXISTS (
      SELECT FROM information_schema.columns
      WHERE table_schema = 'public' AND table_name = 'videos' AND column_name = 'transcoded_s3_key'
    );
  `);
  if (oldColumn.rows[0].exists) {
    await db.query(`ALTER TABLE videos RENAME COLUMN transcoded_s3_key TO av1_s3_key`);
    log("Renamed videos.transcoded_s3_key to av1_s3_key");
  }
  await db.query(`ALTER TABLE videos ADD COLUMN IF NOT EXISTS h264_s3_key VARCHAR(1024)`);

  // size columns (MB) added later
  await db.query(`
    ALTER TABLE videos
      ADD COLUMN IF NOT EXISTS original_size_mb NUMERIC(10, 1),
      ADD COLUMN IF NOT EXISTS h264_size_mb NUMERIC(10, 1),
      ADD COLUMN IF NOT EXISTS av1_size_mb NUMERIC(10, 1)
  `);

  // failed uploads/transcodes record why, so the app can tell the user
  await db.query(`ALTER TABLE videos ADD COLUMN IF NOT EXISTS failure_reason TEXT`);

  // videos encoded before the 'ready' status existed stayed 'uploaded' even once playable
  await db.query(`UPDATE videos SET status = 'ready' WHERE status = 'uploaded' AND h264_s3_key IS NOT NULL`);
}

// Adds the moderation columns. Videos that already exist are marked 'pass' (they were never
// checked) so they stay visible; new rows start 'pending'. The backfill only happens when the
// column is first added, and both statements run in one transaction (a multi-statement query).
async function migrateModeration() {
  const column = await db.query(`
    SELECT EXISTS (
      SELECT FROM information_schema.columns
      WHERE table_schema = 'public' AND table_name = 'videos' AND column_name = 'moderation_status'
    );
  `);
  if (column.rows[0].exists) return;

  await db.query(`
    ALTER TABLE videos
      ADD COLUMN moderation_status VARCHAR(20) NOT NULL DEFAULT 'pass',
      ADD COLUMN moderation_result JSONB,
      ADD COLUMN moderated_at TIMESTAMPTZ;
    ALTER TABLE videos ALTER COLUMN moderation_status SET DEFAULT 'pending';
  `);
  log("Added videos moderation columns, existing videos marked as passed");
}
