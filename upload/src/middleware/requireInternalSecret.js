import crypto from 'crypto';

// For routes only other services call (/internal/...). The gateway doesn't proxy them; this
// check covers anyone who can reach this port directly. INTERNAL_SECRET must match auth's.
export function requireInternalSecret(req, res, next) {
  const expected = process.env.INTERNAL_SECRET;
  const given = req.headers['x-internal-secret'];
  const matches = Boolean(expected) && typeof given === 'string'
    && given.length === expected.length
    && crypto.timingSafeEqual(Buffer.from(given), Buffer.from(expected));
  if (!matches) return res.status(403).json({ message: 'Forbidden' });
  next();
}
