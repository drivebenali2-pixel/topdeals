#!/bin/sh
# Pour un hébergement avec tâche cron (ex. NovaHoster), à lancer toutes les 2 heures :
#   0 */2 * * * /bin/sh /home/TON_COMPTE/public_html/run.sh >> /home/TON_COMPTE/topdeals.log 2>&1
# Exemples fictifs seulement pour les pays sans vraie offre (supprime la ligne pour ne jamais en montrer) :
export DEMO=auto
cd "$(dirname "$0")" || exit 1
python3 collector.py
