# Reconhecimento facial no porteiro Hikvision — Design

Data: 2026-12-17
Status: aprovado em 2026-12-17

## 1. Intenção

A casa tem um porteiro IP Hikvision **DS-KB8112-IM** (porteiro de vila de um botão, câmera 2MP; modelo confirmado pela etiqueta). Quando um dos **3 moradores** chegar, a porta deve **abrir sozinha** e o celular deve receber um aviso. Quando chegar alguém desconhecido, a porta fica fechada e os moradores recebem a foto com um botão para abrir.

O porteiro não tem reconhecimento facial nem detecção de rosto vivo. O reconhecimento roda no **Mac mini** que já fica ligado na casa, que lê o vídeo do porteiro e manda o comando de abrir.

## 2. Objetivos

- Abrir a porta automaticamente para os 3 moradores, sem que eles precisem fazer nada.
- Avisar no celular, com foto, a cada abertura automática e a cada visitante não reconhecido.
- Permitir abrir a porta remotamente pelo aviso ("Abrir").
- Funcionar de dia e de noite, com contraluz razoável.

## 3. Não-objetivos (primeira versão)

- Cadastrar visitantes, prestadores ou acessos temporários.
- Cadastrar rostos pelo celular (o cadastro é por pasta de fotos no Mac mini).
- Interface web ou painel.
- Gravação contínua de vídeo (o porteiro/NVR continua fazendo o que já faz).
- Integração com Home Assistant.

## 4. Anti-objetivos (falha mesmo que "funcione")

- **Uma foto ou vídeo de um morador abrir a porta sozinha.** Por isso a abertura automática exige um segundo fator (seção 6.3).
- Abrir a porta para a pessoa errada por semelhança. Na dúvida, o sistema **não abre** e manda aviso. Falso "não reconheci" é aceitável; falso "reconheci" não.
- O porteiro deixar de funcionar normalmente quando o Mac mini estiver desligado ou com defeito. O Mac mini é um complemento: campainha, app Hik-Connect e abertura manual continuam iguais sem ele.
- Fotos de rostos ou do vídeo saírem da rede da casa, exceto as fotos enviadas no próprio aviso para os moradores.

## 5. Restrições

- Hardware: o Mac mini da casa, modelo Intel mais antigo (troca decidida pelo morador em 2026-12-17, no lugar do Raspberry Pi 5), na mesma rede local do porteiro e dos celulares (confirmado).
- A biblioteca de IA usada no reconhecimento (ONNX Runtime) só tem versões prontas para Mac Intel com macOS 11 ou mais novo (a mais recente exige macOS 13). A versão do macOS precisa ser confirmada.
- O Mac mini não pode dormir (desligar o repouso) e deve religar sozinho depois de queda de energia. O programa roda como serviço do sistema (LaunchDaemon), sem precisar de usuário logado.
- A fechadura já abre hoje pelo app Hik-Connect (confirmado pelo morador), o que indica que o porteiro controla a fechadura.
- O sinal do Wi-Fi chega bem na porta (confirmado pelo morador). Supõe-se que os celulares usam a rede principal da casa, não uma rede de convidados.
- Acesso ao porteiro pela rede local: vídeo RTSP e API ISAPI com autenticação digest. Endereços a confirmar no aparelho:
  - vídeo: `rtsp://<usuario>:<senha>@<ip>:554/Streaming/Channels/101` (principal) e `/102` (secundário)
  - abrir porta: `PUT /ISAPI/AccessControl/RemoteControl/door/1` com `<RemoteControlDoor><cmd>open</cmd></RemoteControlDoor>`
  - eventos (campainha, movimento): `GET /ISAPI/Event/notification/alertStream`
- Rostos são dados pessoais sensíveis (LGPD). Tudo fica guardado só no Mac mini.
- Os 3 moradores têm celular. Cada um precisa ter o "endereço Wi-Fi privado/aleatório" **desligado para a rede de casa**, para o celular ter um endereço MAC fixo.

## 6. Comportamento

### 6.1 Detecção

- O Mac mini lê continuamente o vídeo secundário do porteiro (resolução menor, menos processamento).
- Quando aparece um rosto, o sistema tenta reconhecê-lo em vários quadros seguidos. Só conta como "reconhecido como X" se **a maioria de uma janela curta de quadros** (ex.: 3 de 5) bater com X acima do limiar. Se o rosto for de qualidade baixa (pequeno, borrado, de lado), o quadro é descartado.
- Apertar a campainha também dispara uma tentativa de reconhecimento, mesmo que o rosto já tenha passado antes.

### 6.2 Reconhecimento

- Cada morador tem uma pasta com 5 a 10 fotos (`cadastro/<nome>/`), de preferência tiradas pela própria câmera do porteiro, de dia e de noite.
- Um comando recalcula as assinaturas faciais a partir das pastas.
- Limiar conservador, ajustado com testes reais na porta (seção 9).

### 6.3 Segundo fator: celular do morador acabou de chegar ao Wi-Fi

Decisão do morador: não basta o celular estar na rede; ele precisa **ter acabado de chegar**. Assim, uma foto de um morador que está em casa não abre a porta.

- Cada morador tem um MAC de celular cadastrado.
- O Mac mini acompanha continuamente a presença de cada celular na rede (varredura periódica, ex.: a cada 15–30 s) e guarda o histórico de entradas e saídas.
- Um celular está em **"chegada recente"** quando: ficou **ausente por pelo menos 10 minutos** e **voltou à rede há menos de 2 minutos**.
- Celulares em economia de energia somem por instantes; uma ausência só conta como "saída" depois de vários minutos seguidos sem ser visto. O builder define a tolerância, mas o erro deve ser para o lado de **não** abrir.
- Quando o rosto de X é reconhecido, o Mac mini faz também uma verificação imediata. Se o celular de X ainda não apareceu, tenta de novo por até ~20 segundos enquanto o rosto continua sendo visto, porque o celular pode conectar enquanto a pessoa chega.
- Rosto de X **e** celular de X em chegada recente → abre a porta.
- Cada chegada abre a porta **uma vez só**. Depois de usada, ela deixa de valer.
- Rosto de X sem chegada recente (por exemplo, X já estava em casa, ou saiu sem o celular) → não abre. Aviso "Parece ser X, mas o celular de X não acabou de chegar", com foto e botão Abrir.

### 6.4 Abertura e avisos

- Abertura automática → comando de abrir no porteiro e aviso: "Porta aberta para X" + foto.
- Desconhecido (rosto não reconhecido ou campainha tocada) → aviso com foto e botão **Abrir**.
- Os avisos vão para os 3 moradores por um **bot do Telegram**. Só os 3 moradores cadastrados (por ID do Telegram) podem usar o botão Abrir; cliques de qualquer outra conta são ignorados e registrados.
- O botão Abrir vale por um tempo limitado (ex.: 2 minutos) para evitar abrir a porta por um aviso antigo.
- Intervalo de espera após abrir (ex.: 30 s) para não abrir de novo nem repetir avisos para a mesma pessoa.
- Agrupar avisos: a mesma pessoa desconhecida parada na porta gera um aviso só, não um por segundo.

### 6.5 Falhas

- Porteiro não responde, vídeo cai, celular não é encontrado ou comando de abrir falha → nunca abre "por padrão"; avisa os moradores quando a falha impede uma abertura e tenta reconectar.
- Se o Mac mini ficar fora do ar, o porteiro segue funcionando como hoje.
- O programa roda como serviço do sistema (reinicia sozinho após falhas e ao ligar o Mac mini).

### 6.6 Registro

- Registro local de cada evento: horário, quem (ou desconhecido), pontuação do reconhecimento, se o celular foi achado, se abriu, quem clicou em Abrir.
- Fotos dos eventos guardadas por 30 dias e apagadas automaticamente.

## 7. Abordagens consideradas

| | Abordagem | Troca | Decisão |
|---|---|---|---|
| A | Terminal facial Hikvision (ex.: DS-K1T341/DS-K1T671) com detecção de rosto vivo | Mais seguro e pronto; exige comprar e instalar um aparelho | Recomendada pelo assistente, não escolhida |
| **B** | **Programa próprio no Mac mini usando a câmera do porteiro + segundo fator** | **Sem hardware de câmera novo; sem detecção de rosto vivo, compensado pelo celular no Wi-Fi; mais manutenção** | **Escolhida pelo morador** |
| C | Home Assistant + Frigate + CompreFace | Peças prontas; mesmo problema de rosto vivo; vale mais para quem já usa Home Assistant | Descartada |

Segundo fator: escolhido "celular no Wi-Fi" entre (1) celular no Wi-Fi, (2) rosto + código, (3) só rosto.

## 8. Decisões do morador vs. chamadas do assistente

Decididas pelo morador:
- Abrir automaticamente para moradores e avisar no celular.
- Abordagem B; segundo fator: celular no Wi-Fi, exigindo chegada recente (ausente ≥10 min, conectado há <2 min).
- A fechadura já abre pelo Hik-Connect; Wi-Fi chega bem na porta; modelo DS-KB8112-IM.
- 3 moradores; roda no Mac mini da casa (no lugar do Raspberry Pi 5).

Chamadas do assistente (podem ser trocadas):
- Avisos pelo Telegram, para os 3 moradores; qualquer um dos 3 pode abrir.
- Desconhecido nunca abre sozinho; sempre vira aviso com botão Abrir.
- Morador reconhecido acompanhado de desconhecido: a porta abre e o aviso diz "X chegou com acompanhante", com foto.
- Cadastro por pasta de fotos; sem interface web.
- Fotos guardadas 30 dias.
- Linguagem Python; o projeto fica em repositório próprio, separado do `superpowers`.

## 9. Deixado para quem constrói

- Bibliotecas de detecção e reconhecimento facial adequadas ao Mac mini (ex.: detector SCRFD + modelo ArcFace via ONNX Runtime). Medir quadros por segundo no vídeo secundário. Observação: os modelos pré-treinados do InsightFace são licenciados só para uso não comercial; aqui o uso é doméstico.
- Valor do limiar e da janela de quadros, ajustados com um roteiro de testes na porta: cada morador de dia/noite/contraluz, pessoas não cadastradas, foto de morador mostrada na porta com o celular dele em casa há mais de 2 min (**não** pode abrir), morador chegando de verdade (deve abrir uma vez), morador que sai sem celular e volta (não abre; aviso com botão Abrir).
- Forma exata da varredura de presença (arp-scan, ping + tabela ARP ou lista de clientes do roteador) e tolerância para celulares em modo de economia.
- Confirmar os endpoints ISAPI e RTSP no aparelho real e o número da porta/relé.
- Formato da configuração (IP e usuário do porteiro, token do bot, IDs do Telegram, MACs) e proteção dos segredos no Mac mini.
- Testes automatizados da lógica de decisão (rosto × celular × intervalo de espera × validade do botão) sem depender do hardware.

## 10. Questões em aberto

Nenhuma.
