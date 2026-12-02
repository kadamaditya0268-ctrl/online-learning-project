1. Unzip, then in VS Code: File > Open Folder > eclass
2. Install the "Python" extension when VS Code suggests it
3. Windows: double-click setup.bat   |  Mac/Linux: ./setup.sh
4. Ctrl+Shift+P > Python: Select Interpreter > pick the .venv one
5. Press F5 (or run:  python app.py) and open http://127.0.0.1:5000
Demo student login: demo@example.com / demo123
Dashboard lists enrolled courses; My courses lists courses after the learner opens them.
Learners can remove a course from their own My courses list; it remains on their Dashboard
and available to other users. Opening it again adds it back to My courses.
The About us page introduces the platform; Dashboard and My courses share the home page's
purple page background.
The Info link is available throughout the site and shows the signed-in user's name,
email, and account type. Signed-out visitors can sign in or create an account from that page.
The home page Contact us section displays the Instagram and Facebook names and address provided
for the platform.

Admin setup:
1. Register the account that should be an administrator.
2. From this folder, run:
   .venv\Scripts\flask.exe --app app promote-admin you@example.com
3. Sign in with that account and open /admin to manage courses, sections,
   activities, announcements, and account roles. New registrations are students.
