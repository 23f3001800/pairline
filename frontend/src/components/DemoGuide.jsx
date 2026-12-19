// Mirrors the demo data in backend/app/agents/data.py.
const ORDERS = [
  { id: "A1001", email: "maya@example.com", what: "Wireless earbuds", status: "Shipped" },
  { id: "A1002", email: "sam@example.com", what: "Monitor + HDMI cable", status: "Processing" },
  { id: "A1003", email: "maya@example.com", what: "Smart speaker", status: "Delivered" },
];

export function DemoGuide() {
  return (
    <section className="panel guide" aria-labelledby="guide-heading">
      <h2 id="guide-heading">Demo data</h2>
      <p className="guide-text">
        The agent only shares order details after you give the order number{" "}
        <em>and</em> its email.
      </p>
      <table className="orders">
        <thead>
          <tr>
            <th scope="col">Order</th>
            <th scope="col">Email</th>
            <th scope="col">Status</th>
          </tr>
        </thead>
        <tbody>
          {ORDERS.map((o) => (
            <tr key={o.id}>
              <td>
                <strong>{o.id}</strong>
                <span className="muted">{o.what}</span>
              </td>
              <td className="mono">{o.email}</td>
              <td>
                <span className={`status status-${o.status.toLowerCase()}`}>{o.status}</span>
              </td>
            </tr>
          ))}
        </tbody>
      </table>
      <ul className="tips">
        <li>Use headphones so the agent doesn't hear itself.</li>
        <li>Talk over the agent to interrupt it.</li>
        <li>Phone line: coming soon, via a SIP trunk into LiveKit.</li>
      </ul>
    </section>
  );
}
