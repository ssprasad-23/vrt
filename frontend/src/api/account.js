import apiClient from './client';

// Deleting takes the server a while (it removes every video's files first), and the client's
// default limit is 10s, so this request gets longer. Just above auth's own 25s wait for upload.
const DELETE_ACCOUNT_TIMEOUT_MS = 30000;

// POST /auth/deleteAccount — checks the password, then deletes the account and all its videos.
// 400 wrong password, 409 a video is still processing (try again shortly), 502 couldn't finish
// (nothing is lost: try again). Shown with getErrorMessage, which uses the server's message.
export const deleteAccount = async password => {
  const res = await apiClient.post('/auth/deleteAccount', {password}, {timeout: DELETE_ACCOUNT_TIMEOUT_MS});
  return res.data;
};
