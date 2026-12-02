// auth's calls to the upload service. UPLOAD_SERVICE_URL is its address; INTERNAL_SECRET must
// match upload's.
const TIMEOUT_MS = 25000;

// Asks upload to delete the user's videos and reports. Resolves with the HTTP status (200 done,
// 409 a video is still processing); rejects if upload can't be reached or takes too long.
export async function deleteUploadData(userId) {
  const { UPLOAD_SERVICE_URL, INTERNAL_SECRET } = process.env;
  if (!UPLOAD_SERVICE_URL || !INTERNAL_SECRET) {
    throw new Error('UPLOAD_SERVICE_URL and INTERNAL_SECRET must be set');
  }
  const response = await fetch(`${UPLOAD_SERVICE_URL}/internal/users/${userId}`, {
    method: 'DELETE',
    headers: { 'X-Internal-Secret': INTERNAL_SECRET },
    signal: AbortSignal.timeout(TIMEOUT_MS),
  });
  return response.status;
}
