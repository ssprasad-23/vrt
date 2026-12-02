import pool from '../config/configDB.js'

export const createVideoService = async (videoId, userId, originalS3Key, originalFilename, contentType, description, category) => {
    const result = await pool.query(
      `INSERT INTO videos (video_id, user_id, original_s3_key, original_filename, content_type, description, category, status)
       VALUES ($1, $2, $3, $4, $5, $6, $7, 'pending')
       RETURNING *`,
      [videoId, userId, originalS3Key, originalFilename, contentType, description, category])
    return result.rows[0]
}

export const findVideoById = async (videoId) => {
    const result = await pool.query(
        'SELECT * FROM videos WHERE video_id = $1', [videoId]
    )
    return result.rows[0]
}

// The owner's uploads, newest first, for the My Videos screen.
export const findVideosByUser = async (userId, limit = 100) => {
    const result = await pool.query(
        `SELECT video_id, description, category, status, failure_reason, moderation_status, h264_s3_key, created_at
         FROM videos
         WHERE user_id = $1
         ORDER BY created_at DESC
         LIMIT $2`,
        [userId, limit]
    )
    return result.rows
}

export const deleteVideoById = async (videoId) => {
    const result = await pool.query(
        'DELETE FROM videos WHERE video_id = $1 RETURNING video_id', [videoId]
    )
    return result.rows[0]
}

// Returns true if a new report was added, false if this user already reported this video.
export const addVideoReport = async (videoId, reporterId, reason) => {
    const result = await pool.query(
        `INSERT INTO video_reports (video_id, reporter_id, reason)
         VALUES ($1, $2, $3)
         ON CONFLICT DO NOTHING`,
        [videoId, reporterId, reason]
    )
    return result.rowCount > 0
}

export const markVideoUploaded = async (videoId, originalSizeMb) => {
    const result = await pool.query(
        `UPDATE videos
         SET status = 'uploaded', uploaded_at = now(), original_size_mb = $2
         WHERE video_id = $1
         RETURNING *`,
        [videoId, originalSizeMb]
    )
    return result.rows[0]
}

// Marks a video failed with a reason the app can show. Only moves forward from pending/uploaded,
// so a late failure report can't un-publish a video that's already ready.
export const markVideoFailed = async (videoId, reason) => {
    const result = await pool.query(
        `UPDATE videos
         SET status = 'failed', failure_reason = $2
         WHERE video_id = $1 AND status IN ('pending', 'uploaded')
         RETURNING *`,
        [videoId, reason]
    )
    return result.rows[0]
}

// Columns each transcode output's key and size (MB) are saved in. A whitelist, so the codec from
// an SQS message never ends up in the SQL itself.
export const ENCODED_KEY_COLUMNS = {
    h264: { key: 'h264_s3_key', sizeMb: 'h264_size_mb' },
    av1: { key: 'av1_s3_key', sizeMb: 'av1_size_mb' },
}

// Saves one encoded file's key (media bucket) and size in MB once the transcode service reports
// that output done.
export const setEncodedKey = async (videoId, codec, key, sizeMb) => {
    const columns = ENCODED_KEY_COLUMNS[codec]
    if (!columns) throw new Error(`Unknown codec: ${codec}`)
    const result = await pool.query(
        // the H.264 output is what the feed plays, so its arrival makes the video ready
        `UPDATE videos
         SET ${columns.key} = $2, ${columns.sizeMb} = $3,
             status = CASE WHEN $4::boolean AND status = 'uploaded' THEN 'ready' ELSE status END
         WHERE video_id = $1
         RETURNING *`,
        [videoId, key, sizeMb, codec === 'h264']
    )
    return result.rows[0]
}

// Saves the moderation service's verdict ('pass', 'fail' or 'error') and full result. 'fail' is
// final, and 'error' only replaces 'pending', so a late or repeated message can't undo a verdict.
// Returns undefined if there's no such video or the verdict was ignored.
export const setModerationResult = async (videoId, verdict, result) => {
    const updated = await pool.query(
        `UPDATE videos
         SET moderation_status = $2::varchar, moderation_result = $3, moderated_at = now()
         WHERE video_id = $1 AND moderation_status <> 'fail'
           AND ($2::varchar <> 'error' OR moderation_status = 'pending')
         RETURNING *`,
        [videoId, verdict, JSON.stringify(result)]
    )
    return updated.rows[0]
}

// Every video id the user has, for account deletion (findVideosByUser stops at its limit).
export const findAllVideoIdsByUser = async (userId) => {
    const result = await pool.query('SELECT video_id FROM videos WHERE user_id = $1', [userId])
    return result.rows.map(row => row.video_id)
}

// How long after upload a missing AV1 file still counts as "encoding". After that the encode is
// taken to have failed for good.
const AV1_WAIT_MINUTES = 30

// True if the transcode service could still write files for one of the user's videos: it's
// queued or encoding, its upload link is still usable, or AV1 may still be on the way.
// Abandoned uploads and old videos without AV1 don't count.
export const hasProcessingVideos = async (userId, uploadUrlExpirySeconds) => {
    const result = await pool.query(
        `SELECT EXISTS (
            SELECT 1 FROM videos
            WHERE user_id = $1 AND (
                status = 'uploaded'
                OR (status = 'pending' AND created_at > now() - make_interval(secs => $2))
                OR (status = 'ready' AND av1_s3_key IS NULL AND uploaded_at > now() - make_interval(mins => $3))
            )
        ) AS processing`,
        [userId, uploadUrlExpirySeconds, AV1_WAIT_MINUTES]
    )
    return result.rows[0].processing
}

// Removes the reports the user made. Reports on their own videos go with the videos.
export const deleteReportsByUser = async (userId) => {
    await pool.query('DELETE FROM video_reports WHERE reporter_id = $1', [userId])
}
