import * as ec2 from 'aws-cdk-lib/aws-ec2';
import * as ecs from 'aws-cdk-lib/aws-ecs';
import * as elbv2 from 'aws-cdk-lib/aws-elasticloadbalancingv2';
import { Construct } from 'constructs';

export interface FargateApiProps {
  containerName: string;
  environment?: { [key: string]: string };
  secrets?: { [key: string]: ecs.Secret };
}

export interface FargateApi {
  vpc: ec2.Vpc;
  cluster: ecs.Cluster;
  taskDefinition: ecs.FargateTaskDefinition;
  service: ecs.FargateService;
  loadBalancer: elbv2.ApplicationLoadBalancer;
  listener: elbv2.ApplicationListener;
}

// Shared ECS Fargate + ALB shape for both APIs (Plan 31 D2): constructed
// public-only VPC, cluster, task definition, service, internet-facing ALB
// with an HTTP :80 listener forwarding to the container. Constructs are
// created directly on the passed scope (the stack) with the same ids and
// order the per-stack code used, so construct paths and logical IDs are
// unchanged; this is a plain function, not a nested Construct.
export function createFargateApi(
  scope: Construct,
  props: FargateApiProps,
): FargateApi {
  const vpc = new ec2.Vpc(scope, 'Vpc', {
    natGateways: 0,
    maxAzs: 2,
    subnetConfiguration: [
      {
        name: 'Public',
        subnetType: ec2.SubnetType.PUBLIC,
        cidrMask: 24,
      },
    ],
  });

  const cluster = new ecs.Cluster(scope, 'Cluster', { vpc });

  const taskDefinition = new ecs.FargateTaskDefinition(scope, 'TaskDefinition', {
    cpu: 256,
    memoryLimitMiB: 512,
  });

  taskDefinition.addContainer(props.containerName, {
    containerName: props.containerName,
    // SYNTH PLACEHOLDER ONLY — MUST NOT be deployed as the application.
    // This stock OS image stands in until the infra-local Dockerfile
    // lands (Plan 31 D2/§5); deploying it would front a bare OS image,
    // not the API. fromRegistry stages nothing at synth.
    image: ecs.ContainerImage.fromRegistry(
      'public.ecr.aws/amazonlinux/amazonlinux:2023-minimal',
    ),
    portMappings: [{ containerPort: 8080 }],
    ...(props.environment ? { environment: props.environment } : {}),
    ...(props.secrets ? { secrets: props.secrets } : {}),
  });

  if (taskDefinition.executionRole) {
    for (const secret of Object.values(props.secrets ?? {})) {
      secret.grantRead(taskDefinition.executionRole);
    }
  }

  const service = new ecs.FargateService(scope, 'Service', {
    cluster,
    taskDefinition,
    desiredCount: 1,
    assignPublicIp: true,
    vpcSubnets: { subnetType: ec2.SubnetType.PUBLIC },
  });

  const loadBalancer = new elbv2.ApplicationLoadBalancer(scope, 'LoadBalancer', {
    vpc,
    internetFacing: true,
    vpcSubnets: { subnetType: ec2.SubnetType.PUBLIC },
  });

  const listener = loadBalancer.addListener('HttpListener', {
    port: 80,
    protocol: elbv2.ApplicationProtocol.HTTP,
  });
  listener.addTargets('ServiceTargets', {
    port: 8080,
    targets: [
      service.loadBalancerTarget({
        containerName: props.containerName,
        containerPort: 8080,
      }),
    ],
  });

  return { vpc, cluster, taskDefinition, service, loadBalancer, listener };
}
