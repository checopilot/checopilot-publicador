# Publicador de Reels (CheCopilot Reels Studio)

Este repo lo administra la app. Cada pocos minutos GitHub Actions revisa `schedule.json` y publica en
Instagram los Reels que ya aprobaste y cuya hora llegó. Acá solo hay ids de contenedores y horarios:
el video y la descripción ya están en Instagram esperando, y el token vive en los *secrets* del repo.

No edites los archivos a mano: usá la pestaña «Publicaciones» de la app.
