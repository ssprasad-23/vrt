import express from "express"
import { authenticate } from "../middleware/authenticate.js"
import { requireInternalSecret } from "../middleware/requireInternalSecret.js"
import { initUpload, completeUpload, getVideoStatus, listMyVideos, deleteVideo, reportVideo, deleteUserData } from "../controller/videoController.js"

const router = express.Router()

// GET    /videos              List the caller's own videos, newest first, with thumbnail and playback keys (My Videos screen)
// POST   /videos/upload-init  Create a pending video row and return a presigned URL to upload the file straight to S3
// POST   /videos/:id/complete Confirm the file landed (and is under the size limit), then queue it for transcoding
// GET    /videos/:id          One of the caller's videos' status (pending/uploaded/ready/failed), polled after an upload
// DELETE /videos/:id          Delete one of the user's finished videos: its row and all its files in both buckets
// POST   /videos/:id/report   Report someone else's live video for a reason (recorded in video_reports)

router.get("/videos", authenticate, listMyVideos)
router.post("/videos/upload-init", authenticate, initUpload)
router.post("/videos/:id/complete", authenticate, completeUpload)
router.get("/videos/:id", authenticate, getVideoStatus)
router.delete("/videos/:id", authenticate, deleteVideo)
router.post("/videos/:id/report", authenticate, reportVideo)

// Service-to-service only (not proxied by the gateway): auth removes a deleted account's data
router.delete("/internal/users/:userId", requireInternalSecret, deleteUserData)

export default router
