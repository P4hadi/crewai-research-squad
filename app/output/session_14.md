# Human behaviour in CyberSecurity

## Abstract  
Human behaviour remains the most dynamic and least predictable element in contemporary cybersecurity ecosystems. Recent empirical work demonstrates that phishing susceptibility is modulated by awareness, digital literacy, stress, and cognitive overload, while attackers increasingly leverage artificial intelligence to craft highly targeted spear‑phishing and cryptocurrency‑based scams. Age‑specific vulnerability patterns reveal that individuals aged 18–25 exhibit a 45 % susceptibility rate, surpassing the 30 % rate observed in older cohorts [5]. Traditional technical controls—firewalls, antivirus, encryption—are insufficient when the weakest link is human cognition and emotion [6]. Structured risk assessment frameworks that integrate human factors, such as Use‑Related Risk Analysis (URRA), Use/Application Failure Mode and Effect Analysis (FMEA), and ISO 14971, provide a systematic pathway to map user interactions, identify potential errors, and design mitigations [1]. This review synthesises current trends, architectural frameworks, and practical solutions, underscoring the imperative for socio‑technical integration in future cybersecurity strategies [2].

## Key Technical Trends & Empirical Findings  
The proliferation of sophisticated phishing campaigns underscores the centrality of human behaviour in cyber risk. Empirical studies highlight that phishing success is strongly correlated with the victim’s cybersecurity awareness and digital literacy, while elevated stress levels and cognitive overload amplify susceptibility [3]. Attackers now employ artificial intelligence to generate context‑rich spear‑phishing messages that exploit specific organisational knowledge, thereby increasing the likelihood of credential compromise [3].  

Social engineering, distinct from purely technical exploits, manipulates emotions, trust, and cognitive biases to bypass security controls. The psychological underpinnings of social engineering—authority, scarcity, reciprocity—are exploited to create a sense of urgency or legitimacy, compelling users to disclose sensitive information or perform privileged actions [4]. Unlike traditional malware or network attacks, social engineering thrives on the human element, rendering automated defenses largely ineffective unless complemented by behavioural insights [6].  

Age‑based vulnerability analyses reveal a pronounced disparity: the 18–25 age group demonstrates a 45 % phishing susceptibility rate, whereas older demographics exhibit a 30 % rate (p = 0.01) [5]. This finding suggests that younger users, possibly due to higher digital engagement and lower perceived risk, are disproportionately targeted by attackers. The convergence of heightened digital activity, evolving phishing tactics, and demographic susceptibility necessitates a holistic approach that incorporates behavioural science into risk modelling and mitigation strategies.

## Deep Architecture Analysis & Comparative Overview  
Modern risk assessment frameworks explicitly incorporate human factors to bridge the gap between technical vulnerabilities and socio‑technical interactions. Use‑Related Risk Analysis (URRA) and Use/Application Failure Mode and Effect Analysis (FMEA) provide structured methodologies to identify how users interact with devices, where errors may arise, and how these errors propagate into security incidents [1]. These frameworks align with regulatory guidance from the FDA and ISO 14971, ensuring that human‑centric risk considerations are embedded within broader cybersecurity governance.  

The Human Factors‑Cyber‑Safety Framework further refines this approach by delineating risk and requirement layers that account for user behaviour, task complexity, and contextual variables [2]. By mapping user roles, tasks, contexts, potential errors, and mitigations, organisations can systematically evaluate how human actions influence device security outcomes.  

The following table summarises the empirical susceptibility rates that inform the human‑centric risk matrices:

| Age Group | Susceptibility Rate |
|-----------|---------------------|
| 18–25     | 45 % |
| >25       | 30 % |

The table is derived directly from the quantitative study on phishing susceptibility [5]. These metrics can be integrated into URRA or FMEA matrices to weight risk levels for specific user cohorts, thereby prioritising training and technical controls where they are most needed.

## Implementation Challenges & Practical Solutions  
A primary challenge in operationalising human‑centric risk frameworks is the dynamic nature of user behaviour. Cognitive overload, especially in high‑pressure environments, can erode vigilance, leading to inadvertent credential disclosure or acceptance of malicious attachments [3]. To counteract this, organisations should implement scenario‑based training that mirrors real‑world phishing vectors, thereby reinforcing recognition skills under realistic cognitive loads [6].  

Another obstacle is the integration of human‑factor data into existing technical risk assessment pipelines. Traditional security information and event management (SIEM) systems lack native support for behavioural metrics, necessitating custom extensions or third‑party modules that ingest training completion rates, incident response times, and error logs [1]. Developing a unified dashboard that visualises both technical alerts and human‑behaviour indicators can bridge this gap, enabling security teams to detect anomalous patterns that may signal social‑engineering attempts.  

Finally, sustaining user engagement in continuous education programs is difficult. Gamified learning modules, micro‑learning bursts, and incentive structures have shown promise in maintaining long‑term awareness levels [6]. Coupling these initiatives with periodic risk reassessments ensures that mitigation strategies evolve alongside attacker tactics and user behaviour trends.

## Strategic Conclusion & Future Outlook  
Human behaviour remains the linchpin of cybersecurity resilience. The convergence of advanced phishing techniques, AI‑driven social engineering, and demographic vulnerability profiles demands that organisations move beyond purely technical defenses. Integrating structured human‑factor frameworks—URRA, FMEA, ISO 14971, and the Human Factors‑Cyber‑Safety Framework—into risk assessment processes provides a rigorous foundation for identifying, quantifying, and mitigating behavioural risks [1][2].  

Future research should focus on developing predictive models that combine behavioural data with technical threat intelligence, enabling proactive defence mechanisms that anticipate human‑centric attack vectors. Additionally, longitudinal studies examining the efficacy of adaptive training interventions across diverse user populations will inform evidence‑based policy design. By embedding human behaviour into the core of cybersecurity architecture, organisations can achieve a more resilient and adaptive security posture in an era where the human element is both the greatest asset and the most exploitable vulnerability.