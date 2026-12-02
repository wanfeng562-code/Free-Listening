export default async function teardown() {
  try {
    await fetch('http://127.0.0.1:18765/__test_shutdown', { method: 'POST', headers: { 'X-Test-Token': process.env.FREELISTEN_E2E_TOKEN || '' }, signal: AbortSignal.timeout(5000) });
  } catch { /* The owned server may already have exited. */ }
}
