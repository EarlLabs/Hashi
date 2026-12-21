# Private-node acceptance stand

On the isolated Linux Docker engine, run `make e2e-private-nodes` for the
automated scenario and teardown. It also runs at the end of `make e2e-verify`.
Use the engine's existing Docker context with the current checkout's
`hashi-e2e-control`, `hashi-e2e-m43-prober`, pinned Postgres and Caddy images
already loaded. The browser walk also requires the current `hashi-e2e-browser`
image. Private stand startup uses local images only.

Prewarm from the checkout root on the isolated acceptance engine with cached build
inputs. Use Compose 2.24.4 or newer for mount replacement. These builds send
only the listed files and start no services. The automated gate and the browser walk's `nodes` command
build the device from the local prober before starting the private stand. Only the
device Dockerfile reaches the builder. Package installation uses the signed Alpine
repository during the build. Running clients use the internal measurement network.

```bash
set -eo pipefail
for target in control prober acceptance-browser; do
  case "$target" in
    control) inputs=(control edge pyproject.toml deploy/docker/entrypoint.sh); tag=hashi-e2e-control ;;
    prober) inputs=(deploy/prober/prober.py); tag=hashi-e2e-m43-prober ;;
    acceptance-browser) inputs=(scripts/acceptance/drive.py); tag=hashi-e2e-browser ;;
  esac
  file=deploy/docker/$target.Dockerfile
  tar -cf - "$file" "${inputs[@]}" | docker build --platform linux/amd64 --network none -f "$file" -t "$tag" -
done
make e2e-private-nodes
```

For a browser walk, keep the same shell and Docker context throughout.

```sh
export M44_PRIVATE_WALK=1
scripts/acceptance/stand.sh up
trap 'scripts/acceptance/stand.sh down' EXIT
walk=scripts/acceptance/private-nodes.sh
drive=scripts/acceptance/drive.py
"$drive" begin M44
"$drive" private-login
"$walk" nodes
```

1. On Users, create the synthetic people `assigned` and `ordinary`. On Nodes,
   open the ownership dialog for `private` and assign it to `assigned`.
2. Run `"$walk" shared`, `"$walk" apply` and `"$walk" check-shared` to measure the
   original shared exit. Run `"$walk" dedicated`. Apply shared, private and entry from the
   panel, or run `"$walk" apply` to submit the same nodes to the control API.
   Reload Nodes to see the applied direct and through-entry routes.
3. Run `"$walk" inspect` and `"$walk" check-private`. The latter refreshes
   subscriptions, runs real clients and checks the address seen by the local
   observer. The ordinary entry checks include both Reality and XHTTP.
4. Create `later` in Users. Run `"$walk" later-link` to issue the extra link to
   the ordinary subscriber. Run `"$walk" apply` and `"$walk" check-later`.
5. Publish the private node to everyone and immediately run `"$walk" check-public-refresh`. Then apply and run `"$walk" check-public`.
   This saves and exercises both private-path configurations for each of the three
   nonowner links inside the disposable stand.
6. Assign the node back to `assigned` and immediately run `"$walk" check-refresh`. Then apply and run `"$walk" check-restricted`
   and `"$walk" check-later`. Run `"$walk" cut` and `"$walk" check-outage`.
   Run `"$walk" apply` and `"$walk" check-restricted` to prove recovery and continued denial, then run `"$walk" check-privacy`.
7. End the browser session with `"$drive" end`. Exit the shell to run teardown.

Checks return zero on success. For independent configuration evidence, use
`scripts/acceptance/query.py 'SELECT name, state, owner_user_id FROM nodes ORDER BY name'`.
The private walk grants read access to selected configuration columns. Its
browser hides the issued-link text from snapshots. Use `private-login` to
keep the synthetic login secret out of the driver arguments.

The device container shares the isolated measurement network with the three
nodes and the observer. The helper fetches links from the control plane and
feeds the device either a selected URI or the complete subscription over stdin.

After step 3 run `"$walk" client-list`, `"$walk" client-connect` and
`"$walk" client-check`. Between the cut and recovery in step 6 run
`"$walk" client-outage`. Each hand refreshes the assigned subscriber's document
through anonymous delivery and pipes it to the shipped runner on the isolated device.

### Installed Mac commands

Run `bash ~/hashi-vpn.sh list` for current node, transport and path names.
Use those names exactly, quoting spaces. For example, with shell variables set
from the list, these commands start a foreground SOCKS proxy or measure all routes.

```sh
bash ~/hashi-vpn.sh connect --node "$node" --transport "$transport" --via "$entry" --port "$local_port"
bash ~/hashi-vpn.sh connect --node "$node" --direct --port "$local_port"
bash ~/hashi-vpn.sh check-all --observer "$observer_url"
```

Point the application at the printed loopback SOCKS port. Ctrl-C stops the proxy.
Choose an HTTP(S) observer that returns its peer IP in the response body.
Check-all exits nonzero after reporting every route if any traffic check failed.

### M47 mixed TCP hop replay

On the isolated Linux engine described above, cache the M44 device image as well.
Use a fresh lease per permutation. Run from the checkout root in Bash.

```bash
bash scripts/acceptance/tcp-hops.sh
```

The control API provisions both hops. Real subscription clients measure the shared
and dedicated exits, the configured entry exit, and the refusal of a serving loopback
endpoint. During the TCP cut the ordinary destination observer flags any arriving
measurement request. The health checker uses placed probe credentials and the same
internal measurement endpoint. It must report the candidate down during the cut. Reapply must restore traffic. The acceptance replay uses
the M44 SFTP and process fixtures, including their simulated Compose controls.
Real-host performance, device checks and the owner's cutover decision remain field work.
