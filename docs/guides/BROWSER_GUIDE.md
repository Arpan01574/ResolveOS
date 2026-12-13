# Using ResolveOS in the browser

[Documentation](../README.md) · [First installation](INSTALLATION.md#clean-installation) · [Video chapters](EVALUATION_GUIDE.md#video-chapters)

## Choose a starting point

| Goal | From the repository root | Expected result |
|---|---|---|
| Watch the three recordings | `python app.py --videos` | A local player with chapters, pause, seek, stop and fullscreen. You can also open [index.html](../assets/demo/index.html) directly in a browser from disk. |
| Explore the prepared Studio | `python app.py` | Chrome opens the Northstar Collections admin dashboard. |
| Present the nine guided stops | `python app.py --tour` | Open each chapter in a new tab. Close the tab to return to the guide. |
| Practice signing in | `python app.py --login` | A blank login form for the local Studio. |
| Check a launch without opening a visible window | `python app.py --role requester --check` | The launcher verifies the requester dashboard and exits. |

For interactive use, complete [setup](INSTALLATION.md) once. Start Docker Desktop in Linux container mode and keep the launcher terminal open. Each launch opens a private Chrome window on a temporary loopback address. Closing that window stops its servers. Submitted changes persist. Use a disposable preview for exercises that change review or delivery state.

![The empty Studio sign-in screen](../assets/screenshots/login.png)

## Sign in as the right person

The table lists the generated Studio profiles. The application has four roles. A customer uses the requester role. Issue ownership and review appointments belong to individual records.

| Person | Role | Launch command | Local account key |
|---|---|---|---|
| Anika Rao, customer | Requester | `python app.py --role requester` | `owner` |
| Maya Chen, team administrator | Admin | `python app.py --role admin` | `admin` |
| Theo Martin, assigned engineer | Engineer | `python app.py --role engineer` | `engineer` |
| Nadia Ellis, product reviewer | Stakeholder | `python app.py --role stakeholder` | `stake` |
| Sam Reed, another customer | Requester | `python app.py --role peer` | `peer` |
| Jordan Park, organization boundary test | Admin of a separate organization | Manual login only | `outside` |

For manual login, use the matching entry in the ignored file `.local-tools/ui/studio/accounts.json` on the machine that provisioned Studio. Enter its **email** under **Work email**, enter its generated **password** and select **Sign in**. There is no default password. Keep the file, terminal and password managers out of screen shares. Use **Account → Sign out** to end a session.

For a joint demonstration, launch a separate window per role and search for the issue title in each one. The generated URLs belong to individual launcher sessions. The [three-process setup](INSTALLATION.md#start-three-terminals-in-the-same-checkout) instead uses **[127.0.0.1:8080/login](http://127.0.0.1:8080/login)** and a separate background worker.

## Follow a report across roles

1. **Customer** · Open **New issue**. Enter a short title, reporting period, observed result and comparison source. Use fictional data. Click **Create issue** once. Check the saved text and short issue number in **Conversation**.
2. **Admin** · Open **Issues**, use **Search titles → Apply** and open the matching report. In **Track ownership**, expand **Set up tracking**. Choose Theo under **Accountable team member**, select **Enroll**, enter a reason and confirm. **Change owner** only applies to an already enrolled issue.
3. **Engineer** · Find the same title and number. Check the original report and owner in **Conversation**. Use **Ownership** for dependencies and **Notifications** for follow-ups. A new Studio issue has no generated solution. Studio saves the report with inference disabled.
4. **Customer** · When a question is visible, use its answer form and keep unknown facts explicit. After a delivered outcome is ready, review the evidence in **Ownership** and submit the actual result. A staff check alone cannot supply requester confirmation.
5. **Admin** · Inspect the current cycle and unresolved conditions before closure. A requester can reopen a closed report when the problem returns.

| [What the customer submits](../assets/screenshots/report.png) | [How the admin assigns it](../assets/screenshots/owner.png) | [What the engineer receives](../assets/screenshots/assigned.png) |
|---|---|---|
| ![Report with two totals](../assets/screenshots/report.png) | ![Enrollment reason](../assets/screenshots/owner.png) | ![Assigned conversation](../assets/screenshots/assigned.png) |

## Explore existing decisions without changing them

| Open | What to inspect |
|---|---|
| **Collection dashboard discrepancy → Engineering** | Compare the [failed attempt](../assets/screenshots/failed.png) with the [second diff](../assets/screenshots/verified-diff.png). Both were supplied for a controlled Docker exercise. Review remains separate. |
| **Improve agent productivity → Product** | Expand **Revision history**, choose **Compare to v2**, then follow **Ownership** to the prerequisite ticket. |
| **Weekly reporting pilot · Service team → Product** | Sign in as the stakeholder. Review the disclosed revision, scope and decision history. An appointment and exact revision determine who may decide. |
| **Customer download access → Product** | As admin, compare the two conflicting positions. Leave the decision open during a tour. |
| **Evening calling restrictions → Conversation** | Read the saved policy finding and evidence. |
| **Validate the reporting guide → Ownership** | See what the requester must validate. Leave the form unsent unless authorized to decide. |

The peer account can test whether another customer’s reports stay private. The outside account belongs to another organization. Never give customers access to the machine’s Studio launcher or generated login file. For separately managed users and worker dispatch, see [authorized operation](INSTALLATION.md#authorized-operation).

## If something looks wrong

* **No login or missing database** · Check Docker Desktop, the original Studio volume and the project virtual environment. Use `python app.py --check`. Keep existing accounts and data intact.
* **A screen is missing** · Verify the current account, organization, issue owner and reviewer appointment. A requester cannot inspect a code diff.
* **The issue is missing** · Check the instance and search by title. The intake clip uses a separate preview database. The Studio dashboard has its own records.
* **Model replies are paused** · This is expected in Studio. Ordinary demo startup disables inference, remote resume and publication. It leaves other running workers alone.
* **A recording downloads or opens as source** · Open [the player](../assets/demo/index.html) from the local checkout. Keep all three MP4 files beside the player.
