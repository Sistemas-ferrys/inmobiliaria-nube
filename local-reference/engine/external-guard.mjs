// All real provider access is denied in the local simulation environment.
// Test doubles must be injected by tests; this never invents remote success.
export function externalAllowed() {
 if (String(process.env.SIMULATION_MODE||'false').toLowerCase()==='true') {
  throw new Error('SIMULATION_MODE: conexión externa bloqueada; utilizar el simulador o un doble de prueba');
 }
}
