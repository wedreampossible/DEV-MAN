DEV-MAN
Creative projects, equipment, and AI collaboration

Getting started on Linux

On a compatible Ubuntu or Debian desktop, open the separate devman-studio .deb
file in your graphical package installer and choose Install. Open DEV-MAN from
your Applications menu when it finishes.

To use the portable archive, extract the entire DEV-MAN folder. Open a terminal
in that folder and run one of these commands.

  sh "Start DEV-MAN.sh"
  sh "Install DEV-MAN.sh"

Start runs a private copy of the application on this computer. You can run that
command from a flash drive, including exFAT or a drive mounted with noexec.
Install adds DEV-MAN to your personal Applications menu. Both commands verify
the runtime files before using them. To check the package and system libraries
without opening a window, use:

  sh "Start DEV-MAN.sh" --check

For AI coding sessions, the default workspace is "DEV-MAN Projects" in your home
folder. To work on another project, pass an existing directory:

  sh "Start DEV-MAN.sh" --workspace "/path/to/your/project"

The same option on the installer saves that directory in your personal launcher.

Accounts and projects

Open AI Collaboration and choose your assistant. Follow the sign-in shown by the
provider. Your browser or the provider's official client manages your account.
Desktop runtime files contain only the application and its helpers. Private
project data lives under XDG_DATA_HOME/devman on the computer, normally
~/.local/share/devman. Remove the drive after the app opens if desired.
To share the app with someone else, give them the original distribution archive.

Requirements

Linux x86-64 with a graphical desktop, glibc 2.39 or newer, Python 3.9 or
newer, GTK 3, WebKitGTK 4.1 (2.42 or newer) and libsoup 3. This build was prepared on Kubuntu
26.04. A compatible default browser opens provider chats. Project coding
sessions require a terminal such as Konsole and the selected provider's client.
For the optional OpenAI API and MCP helpers, install Node.js 22 or newer.
The local navigation connector also uses python3-gi and gir1.2-atspi-2.0 and
requires desktop accessibility. For optional Lumo editing, choose an explicit
project folder and add the separate coding connector shown in AI Collaboration.
Choose approval settings for create_source_directory, create_source_file and
replace_source_text in Lumo. “Ask human” shows each proposed change. Choose
“Auto-approve” if you want Lumo to apply edits directly in that trusted folder.
Paired coding opens the provider chat in your browser alongside the official
coding client in DEV-MAN. KDE Plasma 6 can tile compatible browser windows
automatically. On other desktops, arrange the two windows yourself. Browser
transfers stay drafts until you send them. When a browser cannot accept drafts
directly, click its message box and paste the copied reply.
Local chat requires Ollama and an installed model on this computer. The optional DEV-MAN source preview requires a separate
developer checkout in ~/DEV-MAN. See THIRD-PARTY.txt for dependency notices.

Removing the application

Use your package manager to remove the .deb installation. For a per-user install,
remove app.devman.studio.desktop from your user applications directory and
delete the devman-studio runtime directories under your user data and cache
directories. Your project catalog is stored separately in the devman directory.
