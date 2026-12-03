YASH - Terminal + File host + Telegram Bot host
================================================

Files:
  yash.py         Server (web console + file host + live runner + bot launcher)
  index.html      Web console UI
  yash_bot.py     Telegram bot
  yash_cli.py     Old offline CLI (optional, not needed)
  requirements.txt

Setup (Termux, ek baar):
  pkg update && pkg upgrade -y
  pkg install python -y
  termux-setup-storage
  cd ~/yash            (yahan sab files rakhein)
  pip install -r requirements.txt

Chalana:
  python yash.py
  Browser me kholen: http://localhost:1111   (same WiFi par: http://PHONE-IP:1111)

Python file run:
  - Folder icon se .py file upload karein -> apne aap run hogi, output live dikhega.
  - Ya console me: run hello.py
  - Input chahiye to: in <text>      (jaise input() wale prompt ke liye)
  - Band karne ke liye: kill   ya   STOP button

Telegram bot (phone par hi host hoga):
  1. Telegram me @BotFather -> /newbot -> token copy karein.
  2. Console me: bot token <TOKEN>     (token bot_token.txt me save hoga)
  3. Console me: bot start
  4. Telegram me apne bot ko /start bhejein. Pehla /start karne wala owner banta hai.
     (Turant /start bhejein, ya OWNER_ID env variable set karein.)
  Bot commands: /ls /cat <f> /get <f> /run <f.py> /rm <f>  (phone band ho to bot bhi band)

Background:
  termux-wake-lock          (Termux band na ho)

Notes:
  - Script run aur bot control sirf phone ke browser (localhost) se hote hain.
  - Upload/delete same WiFi par kisi bhi device se ho sakte hain. Public WiFi par na chalayein.
  - Telegram se file download limit 20 MB (Telegram ki limit).

Zip project hosting (naya):
  - Zip upload karein (jaise Jwt_Master.zip). Ye apne aap extract hoti hai (yash_projects folder me)
    aur entry file (server.py / app.py / main.py) dhoondh kar host ho jaati hai.
  - requirements.txt ho to pehle apne aap install hoti hai (pip).
  - Console me: host <project_name>   ya file manager me ▶ button.
  - Project ka server URL console me dikhega (jaise http://127.0.0.1:5000). Browser me wo URL kholen.
  - Console me: projects   (saare projects aur unki entry file)
  - Zip ke andar server.py root me ho ya ek folder ke andar (2 level tak), dono chalenge.
  - Project ka server agar 0.0.0.0 par bind kare to same WiFi se bhi khul sakta hai.

Fixed (default) file:
  - Folder icon me .py ya zip ke aage ☆ dabayein (⭐ ban jayega), ya console: default <file>
  - Ye file START dabane par aur server start hone par apne aap chalegi.
  - default clear  se hatayein.

Telegram bot:
  - Token save ho to START dabane par bot bhi apne aap start hoga.

Bot ek hi token par ek hi baar chal sakta hai (Telegram "Conflict" error = do bot ek saath).
  - Agar aapne apni bot .py file default/host ki hai, to built-in bot apne aap start nahi hota.
  - Built-in bot chahiye to: default clear, phir "bot start".
  - Purana bot chal raha ho to: ps (pid dekhein), kill <pid>.

Important (Android):
  - Project ko /storage/emulated/0 (Download/Telegram) me mat chalayein; wahan .so files load nahi hoti.
  - Folder Termux me rakhein: cp -r /storage/emulated/0/Download/Telegram/yash_hosted_v7 ~/yash
  - Uploads/projects apne aap ~/yash_data me save hote hain.
