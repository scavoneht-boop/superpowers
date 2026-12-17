# Reconhecimento facial no porteiro Hikvision — Design

Data: 2026-12-17
Status: rascunho para aprovação

## 1. Intenção

A casa tem um porteiro IP Hikvision **DS-KB8112** (provavelmente DS-KB8112-IM, porteiro de vila de um botão, câmera 2MP). Quando um dos **3 moradores** chegar, a porta deve **abrir sozinha** e o celular deve receber um aviso. Quando chegar alguém desconhecido, a porta fica fechada e os moradores recebem a foto com um botão para abrir.

O porteiro não tem reconhecimento facial nem detecção de rosto vivo. O reconhecimento roda em um **Raspberry Pi 5** na rede da casa, que lê o vídeo do porteiro e manda o comando de abrir.

## 2. Objetivos

- Abrir a porta automaticamente para os 3 moradores, sem que eles precisem fazer nada.
- Avisar no celular, com foto, a cada abertura automática e a cada visitante não reconhecido.
- Permitir abrir a porta remotamente pelo aviso ("Abrir").
- Funcionar de dia e de noite, com contraluz razoável.

## 3. Não-objetivos (primeira versão)

- Cadastrar visitantes, prestadores ou acessos temporários.
- Cadastrar rostos pelo celular (o cadastro é por pasta de fotos no Pi).
- Interface web ou painel.
- Gravação contínua de vídeo (o porteiro/NVR continua fazendo o que já faz).
- Integração com Home Assistant.

## 4. Anti-objetivos (falha mesmo que "funcione")

- **Uma foto ou vídeo de um morador abrir a porta sozinha.** Por isso a abertura automática exige um segundo fator (seção 6.3).
- Abrir a porta para a pessoa errada por semelhança. Na dúvida, o sistema **não abre** e manda aviso. Falso "não reconheci" é aceitável; falso "reconheci" não.
- O porteiro deixar de funcionar normalmente quando o Pi estiver desligado ou com defeito. O Pi é um complemento: campainha, app Hik-Connect e abertura manual continuam iguais sem ele.
- Fotos de rostos ou do vídeo saírem da rede da casa, exceto as fotos enviadas no próprio aviso para os moradores.

## 5. Restrições

- Hardware: Raspberry Pi 5 (recomendado 8 GB, com cooler ativo e cabo de rede), na mesma rede local do porteiro.
- A fechadura já abre hoje pelo app Hik-Connect (confirmado pelo morador), o que indica que o porteiro controla a fechadura. Falta confirmar o modelo exato pela etiqueta.
- O sinal do Wi-Fi chega bem na porta (confirmado pelo morador). Supõe-se que os celulares usam a rede principal da casa, não uma rede de convidados.
- Acesso ao porteiro pela rede local: vídeo RTSP e API ISAPI com autenticação digest. Endereços a confirmar no aparelho:
  - vídeo: `rtsp://<usuario>:<senha>@<ip>:554/Streaming/Channels/101` (principal) e `/102` (secundário)
  - abrir porta: `PUT /ISAPI/AccessControl/RemoteControl/door/1` com `<RemoteControlDoor><cmd>open</cmd></RemoteControlDoor>`
  - eventos (campainha, movimento): `GET /ISAPI/Event/notification/alertStream`
- Rostos são dados pessoais sensíveis (LGPD). Tudo fica guardado só no Pi.
- Os 3 moradores têm celular. Cada um precisa ter o "endereço Wi-Fi privado/aleatório" **desligado para a rede de casa**, para o celular ter um endereço MAC fixo.

## 6. Comportamento

### 6.1 Detecção

- O Pi lê continuamente o vídeo secundário do porteiro (resolução menor, menos processamento).
- Quando aparece um rosto, o sistema tenta reconhecê-lo em vários quadros seguidos. Só conta como "reconhecido como X" se **a maioria de uma janela curta de quadros** (ex.: 3 de 5) bater com X acima do limiar. Se o rosto for de qualidade baixa (pequeno, borrado, de lado), o quadro é descartado.
- Apertar a campainha também dispara uma tentativa de reconhecimento, mesmo que o rosto já tenha passado antes.

### 6.2 Reconhecimento

- Cada morador tem uma pasta com 5 a 10 fotos (`cadastro/<nome>/`), de preferência tiradas pela própria câmera do porteiro, de dia e de noite.
- Um comando recalcula as assinaturas faciais a partir das pastas.
- Limiar conservador, ajustado com testes reais na porta (seção 9).

### 6.3 Segundo fator: celular do morador no Wi-Fi de casa

- Cada morador tem um MAC de celular cadastrado.
- Quando o rosto de X é reconhecido, o Pi verifica **naquele momento** se o celular de X está na rede (varredura ARP direcionada). Se não achar, tenta de novo por até ~20 segundos (o celular pode estar se conectando enquanto a pessoa chega), desde que o rosto continue sendo visto.
- Rosto de X **e** celular de X presente → abre a porta.
- Rosto de X sem o celular de X → não abre; aviso "Parece ser X, mas o celular de X não está na rede" com foto e botão Abrir.

### 6.4 Abertura e avisos

- Abertura automática → comando de abrir no porteiro e aviso: "Porta aberta para X" + foto.
- Desconhecido (rosto não reconhecido ou campainha tocada) → aviso com foto e botão **Abrir**.
- Os avisos vão para os 3 moradores por um **bot do Telegram**. Só os 3 moradores cadastrados (por ID do Telegram) podem usar o botão Abrir; cliques de qualquer outra conta são ignorados e registrados.
- O botão Abrir vale por um tempo limitado (ex.: 2 minutos) para evitar abrir a porta por um aviso antigo.
- Intervalo de espera após abrir (ex.: 30 s) para não abrir de novo nem repetir avisos para a mesma pessoa.
- Agrupar avisos: a mesma pessoa desconhecida parada na porta gera um aviso só, não um por segundo.

### 6.5 Falhas

- Porteiro não responde, vídeo cai, celular não é encontrado ou comando de abrir falha → nunca abre "por padrão"; avisa os moradores quando a falha impede uma abertura e tenta reconectar.
- Se o Pi ficar fora do ar, o porteiro segue funcionando como hoje.
- O programa roda como serviço do sistema (reinicia sozinho após falhas e ao ligar o Pi).

### 6.6 Registro

- Registro local de cada evento: horário, quem (ou desconhecido), pontuação do reconhecimento, se o celular foi achado, se abriu, quem clicou em Abrir.
- Fotos dos eventos guardadas por 30 dias e apagadas automaticamente.

## 7. Abordagens consideradas

| | Abordagem | Troca | Decisão |
|---|---|---|---|
| A | Terminal facial Hikvision (ex.: DS-K1T341/DS-K1T671) com detecção de rosto vivo | Mais seguro e pronto; exige comprar e instalar um aparelho | Recomendada pelo assistente, não escolhida |
| **B** | **Programa próprio no Raspberry Pi usando a câmera do porteiro + segundo fator** | **Sem hardware de câmera novo; sem detecção de rosto vivo, compensado pelo celular no Wi-Fi; mais manutenção** | **Escolhida pelo morador** |
| C | Home Assistant + Frigate + CompreFace | Peças prontas; mesmo problema de rosto vivo; vale mais para quem já usa Home Assistant | Descartada |

Segundo fator: escolhido "celular no Wi-Fi" entre (1) celular no Wi-Fi, (2) rosto + código, (3) só rosto.

## 8. Decisões do morador vs. chamadas do assistente

Decididas pelo morador:
- Abrir automaticamente para moradores e avisar no celular.
- Abordagem B; segundo fator: celular no Wi-Fi.
- 3 moradores; Raspberry Pi 5.

Chamadas do assistente (podem ser trocadas):
- Avisos pelo Telegram, para os 3 moradores; qualquer um dos 3 pode abrir.
- Desconhecido nunca abre sozinho; sempre vira aviso com botão Abrir.
- Morador reconhecido acompanhado de desconhecido: a porta abre e o aviso diz "X chegou com acompanhante", com foto.
- Cadastro por pasta de fotos; sem interface web.
- Fotos guardadas 30 dias.
- Linguagem Python; o projeto fica em repositório próprio, separado do `superpowers`.

## 9. Deixado para quem constrói

- Bibliotecas de detecção e reconhecimento facial adequadas ao Pi 5 (ex.: detector SCRFD + modelo ArcFace via ONNX Runtime). Medir quadros por segundo no vídeo secundário. Observação: os modelos pré-treinados do InsightFace são licenciados só para uso não comercial; aqui o uso é doméstico.
- Valor do limiar e da janela de quadros, ajustados com um roteiro de testes na porta: cada morador de dia/noite/contraluz, pessoas não cadastradas, foto de morador mostrada no celular (deve **não** abrir porque, embora o rosto possa bater, o teste deve confirmar que sem o celular na rede nada abre).
- Forma exata da varredura de presença (arp-scan direcionado, ping + tabela ARP) e tolerância para celulares em modo de economia.
- Confirmar os endpoints ISAPI e RTSP no aparelho real e o número da porta/relé.
- Formato da configuração (IP e usuário do porteiro, token do bot, IDs do Telegram, MACs) e proteção dos segredos no Pi.
- Testes automatizados da lógica de decisão (rosto × celular × intervalo de espera × validade do botão) sem depender do hardware.

## 10. Questões em aberto

- Morador já em casa: exigir que o celular "acabou de chegar" (ausente ≥10 min, conectado há <2 min) ou só "está na rede"? Muda a seção 6.3.
- Confirmar o modelo exato pela etiqueta do aparelho.
