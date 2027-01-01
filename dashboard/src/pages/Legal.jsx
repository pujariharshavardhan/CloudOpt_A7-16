import { Link } from "react-router-dom";
import { PageHead } from "../components/ui.jsx";

// Plain-language terms and privacy notice for the academic demo (checklist items 26 and 27).
// Each page stays under about 350 words.

export function Terms() {
  return (
    <>
      <PageHead title="Terms of use" sub="CloudOpt, capstone project of Batch A7-16, Mohan Babu University." />
      <article className="legal" data-testid="terms">
        <p className="dated">Last updated 19 November 2026.</p>
        <h2>What this is</h2>
        <p>
          CloudOpt is a student capstone project. It is a demonstration for an academic review, not a commercial service. Nobody sells it,
          supports it under contract or runs it for you. You run your own copy on your own machine.
        </p>
        <h2>No warranty</h2>
        <p>
          The software is provided as is, without any warranty. The predictions, cost figures and recommendations can be wrong. Do not use
          them as the only basis for decisions about real systems or real money. The authors are not liable for any loss that comes from
          using it.
        </p>
        <h2>What the actions touch</h2>
        <p>
          By default the Approve, Execute and Undo buttons act on a simulated AWS account kept in a local file, or on an AWS-compatible
          emulator (LocalStack or moto server) if you start one. Nothing reaches Amazon Web Services in either case.
        </p>
        <p>
          If you configure real AWS credentials and switch the platform to the Boto3 adapter, executed actions stop, resize or delete real
          resources in that account. You are then responsible for the permissions you grant, for every change made, and for any AWS charges.
          Use a test account with a billing alarm and the read-only and execute policies in <code>docs/</code>.
        </p>
        <h2>Data and licences</h2>
        <p>
          The study uses the public Bitbrains VM trace under its own terms. Third-party libraries and the bundled fonts keep their own
          licences. How the demo handles data is described in the <Link to="/privacy">privacy notice</Link>.
        </p>
        <h2>Changes</h2>
        <p>These terms may change as the project changes. The date above shows the current version.</p>
      </article>
    </>
  );
}

export function Privacy() {
  return (
    <>
      <PageHead title="Privacy" sub="How the CloudOpt demo handles data." />
      <article className="legal" data-testid="privacy">
        <p className="dated">Last updated 19 November 2026. Applies to CloudOpt, capstone project of Batch A7-16, Mohan Babu University.</p>
        <h2>Short version</h2>
        <p>The demo collects no personal data. Everything it stores stays on the machine that runs it.</p>
        <h2>What is stored</h2>
        <ul>
          <li>
            The name you type in the Operator field. It is saved in your browser (local storage) so you do not retype it, and written to the
            local database as the approver or executor of each action you take. It is not sent anywhere else.
          </li>
          <li>Resource inventory, utilisation metrics, predictions, recommendations and the action log of the simulated or configured account.</li>
        </ul>
        <h2>What is not done</h2>
        <ul>
          <li>No accounts, no sign-in, no cookies.</li>
          <li>No analytics, tracking or advertising.</li>
          <li>
            No third-party requests from the dashboard. The fonts are bundled with the build, and the page only talks to the CloudOpt API on the
            same host.
          </li>
        </ul>
        <p>
          If you configure real AWS credentials, the platform calls the AWS APIs of your account. That traffic is between your machine and
          AWS and is covered by your agreement with AWS.
        </p>
        <h2>How to delete it</h2>
        <p>
          Stop the server and delete the SQLite database file (<code>cloudopt.db</code> by default, or the file named in{" "}
          <code>CLOUDOPT_DB__URL</code>) and the simulated account file next to it (<code>cloudopt.sim.json</code>). To clear the saved
          operator name, clear this site's data in your browser.
        </p>
        <h2>Contact</h2>
        <p>
          Questions go to the project team, Batch A7-16, through the department. See also the <Link to="/terms">terms of use</Link>.
        </p>
      </article>
    </>
  );
}
