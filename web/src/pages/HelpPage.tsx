import { useState } from 'react';
import { Link } from 'react-router-dom';
import { PageTitle, card, input } from '../components/ui';

const guides = [
  { title: 'Get started and find lights', path: '/settings', steps: ['Connect bulbs to your Wi-Fi using the LIFX app first.', 'Open Settings → Network and check the broadcast address. Add known light IPs or a scan range if discovery fails.', 'Open Lights to see available bulbs. Check power and firewall permissions if a bulb remains offline.'] },
  { title: 'Control individual lights', path: '/lights', steps: ['Open Lights and choose a bulb.', 'Adjust power, brightness, color or white temperature. Use a global preset for a reusable setting.', 'Use Stop on an active scene to restore its previous state when available.'] },
  { title: 'Create groups and group presets', path: '/groups', steps: ['Create a group and select its member lights.', 'Open the group preset editor to configure and test the desired light states.', 'Save the preset. It is specific to that group. Hide a group from the Groups page if you only use it for automation.'] },
  { title: 'Create and apply scenes', path: '/scenes', steps: ['Open Scenes and create or capture a scene.', 'Configure selected lights and optional pattern assignments, then save.', 'Apply a scene from Scenes or the scene menu. Stop an active scene to restore its prior state when available.'] },
  { title: 'Use reusable patterns', path: '/patterns', steps: ['Choose a standard pattern or create your own sequence of colors and step durations.', 'Select lights or groups, then select Start on selected. Standalone patterns require online, powered-on lights.', 'Use Stop on selected to end the pattern. Add standard patterns imports missing entries without overwriting edits.'] },
  { title: 'Use global presets', path: '/lights', steps: ['An administrator can manage Global Presets and add standard presets.', 'Open an individual light and choose a global preset.', 'Global presets can preserve power and brightness, depending on the preset configuration.'] },
  { title: 'Schedule lighting', path: '/schedules', steps: ['Create a schedule and choose a time or sunrise/sunset.', 'Select days, actions and target lights or groups. Set location in Settings for solar events.', 'Enable the schedule. The server runs it even when no browser is open.'] },
  { title: 'Favorites and dashboard', path: '/', steps: ['Open the dashboard and add the lights, groups or scenes you use often.', 'Use the favorites view controls to choose a layout that fits your device.', 'Select a favorite to activate it; where supported, select it again to undo or turn it off.'] },
];
const faqs = [
  ['Do I need the internet?', 'No. The controller sends LAN commands directly to LIFX bulbs. Your browser and controller need local network access.'],
  ['Why are lights offline?', 'Check that the bulbs are powered, connected to the same reachable LAN, and that UDP traffic is permitted. Try adding their IPs in Settings.'],
  ['What is the difference between presets, patterns and scenes?', 'Global presets are reusable single-light settings; group presets capture settings for a specific group; patterns are timed color sequences; scenes combine selected light states and patterns.'],
  ['Do schedules run with the browser closed?', 'Yes, as long as the backend is running. They use the server clock.'],
  ['Will adding standard items overwrite my own?', 'No. Matching IDs and names are skipped. You can edit or delete imported entries.'],
  ['Can I access the external API over the internet?', 'Do not port-forward this service. Use a trusted local network or a properly secured private connection.'],
  ['Why did a light not change even though the API succeeded?', 'LIFX LAN commands are sent over UDP. A response describes the requested/optimistic state, not guaranteed delivery; check the state again after polling.'],
];
const example = 'curl http://localhost:8080/api/v1/state \\\n  -H "Authorization: Bearer $LIFX_API_TOKEN"';
const command = 'curl -X POST http://localhost:8080/api/v1/light/LIGHT_ID \\\n  -H "Authorization: Bearer $LIFX_API_TOKEN" \\\n  -H "Content-Type: application/json" \\\n  -d \'{"power":true,"h":275,"s":90,"b":25,"transition":2}\'';
export function HelpPage() {
  const [query, setQuery] = useState('');
  const match = (s: string) => s.toLowerCase().includes(query.trim().toLowerCase());
  return <>
    <PageTitle title="Help / Docs" subtitle="Guides, frequently asked questions, and external API reference." />
    <input className={input + ' mb-4'} value={query} onChange={e => setQuery(e.target.value)} placeholder="Search help" aria-label="Search help" />
    <div className="grid gap-4">
      <section className={card}><h2 className="text-lg font-semibold">Guides</h2>
        {guides.filter(g => match(g.title + ' ' + g.steps.join(' '))).map(g => <details key={g.title} className="border-b border-line py-2"><summary className="cursor-pointer font-semibold">{g.title}</summary><ol className="list-decimal pl-6">{g.steps.map(s => <li key={s}>{s}</li>)}</ol><Link to={g.path}>Open page</Link></details>)}
      </section>
      <section className={card}><h2 className="text-lg font-semibold">Frequently asked questions</h2>
        {faqs.filter(([q,a]) => match(q + ' ' + a)).map(([q,a]) => <details key={q} className="border-b border-line py-2"><summary className="cursor-pointer font-semibold">{q}</summary><p>{a}</p></details>)}
      </section>
      {match('API external token setup automation developer reference endpoints curl state lights groups scenes patterns presets stop') && <section className={card}>
        <h2 className="text-lg font-semibold">External API</h2>
        <p>Disabled by default. Enable the API in Settings → Admin, then create a service account in User Management and issue a scoped token. Copy it when shown and keep it private. Set LIFX_API_TOKEN in your client shell for the examples below; the backend does not require an environment token.</p>
        <p>All requests use Authorization: Bearer TOKEN. The API shares the existing server port. Use the state response to obtain real IDs.</p>
        <pre className="overflow-x-auto whitespace-pre-wrap rounded bg-soft p-3">{example}</pre>
        <pre className="overflow-x-auto whitespace-pre-wrap rounded bg-soft p-3">{command}</pre>
        <ul className="list-disc break-words pl-6">
          <li>GET /api/v1/state — discover lights, groups, scenes, patterns, presets and schedules.</li>
          <li>GET /api/v1/lights, groups, scenes, patterns, global-presets or schedules — list resources; append /ID for details. Use ?search=NAME or lights?online=true to filter. Read scope required.</li>
          <li>GET /api/v1/capabilities — available resource collections and token scopes.</li>
          <li>POST /api/v1/light/ID, /group/ID or /all — power, h (0–360), s and b (0–100), k (1500–9000), transition seconds (0–7200).</li>
          <li>POST /api/v1/scene/ID/apply — activate a scene.</li>
          <li>POST /api/v1/pattern/ID/apply — JSON body with lights: array of light IDs.</li>
          <li>POST /api/v1/stop-lights — JSON body with lights: array of light IDs.</li>
          <li>POST /api/v1/light/ID/global-preset/PRESET_ID — apply a preset.</li>
        </ul>
        <p>Errors: 400 invalid input, 401 invalid token, 403 insufficient scope, 404 disabled or missing resource, 405 invalid method, 409 unavailable lights. Never share your API token or expose the server directly to the internet.</p>
      </section>}
    </div>
  </>;
}
